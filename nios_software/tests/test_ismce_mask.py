from pathlib import Path
import sys
import tempfile
import unittest

try:
    import tkinter
except ImportError:
    tkinter = None

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
from ismce_run import fnv1a, mailbox_layout, read_mask_words, rgb_to_words  # noqa: E402


# Substitui apenas o Quartus e a memória da FPGA. O script Tcl executado é o de produção.
MOCK_JTAG = """
package provide ::quartus::jtag 1
package provide ::quartus::insystem_memory_edit 1
proc get_hardware_names {} {return {mock}}
proc get_device_names {args} {return {{EP4CE115 (0x020F70DD)}}}
proc get_editable_mem_instances {args} {return {{0 a b c d MBOX} {1 a b c d IMG}}}
proc begin_memory_edit {args} {}
proc end_memory_edit {} {}
proc exit {code} {error "quartus_stp: exit $code"}

rename after real_after
proc after {milliseconds} {
    # O comando libera a MBOX no primeiro intervalo de polling.
    set ::memory(0,2) 00000000
}

proc option {options name} {
    return [lindex $options [expr {[lsearch -exact $options $name] + 1}]]
}

proc write_content_to_memory {args} {
    global memory mask_words mask_length reads
    set index [option $args -instance_index]
    set start [option $args -start_address]
    set count [option $args -word_count]
    set content [option $args -content]
    if {$index == 1 && $memory(0,2) ne "00000000"} {
        error "IMG escrita antes de a captura anterior liberar a MBOX"
    }
    for {set i 0} {$i < $count} {incr i} {
        set position [expr {8 * ($count - 1 - $i)}]
        set memory($index,[expr {$start + $i}]) \
            [string range $content $position [expr {$position + 7}]]
    }
    if {$index == 0 && $start == 2} {
        if {$memory(0,2) eq "00000002"} {
            incr reads
            set offset [expr "0x$memory(0,48)"]
            set bytes [expr {min(824, $mask_length - $offset)}]
            set memory(0,49) [format %08X $bytes]
            for {set i 0} {$i < ($bytes + 3) / 4} {incr i} {
                set memory(0,[expr {50 + $i}]) [lindex $mask_words [expr {$offset / 4 + $i}]]
            }
        }
    }
}

proc read_content_from_memory {args} {
    global memory
    set index [option $args -instance_index]
    set start [option $args -start_address]
    set count [option $args -word_count]
    if {$index == 0 && ($count > 1 || $start >= 16) && $memory(0,2) ne "00000000"} {
        error "resultado lido antes de a MBOX confirmar o comando"
    }
    set words {}
    for {set i 0} {$i < $count} {incr i} {
        set key $index,[expr {$start + $i}]
        if {[info exists memory($key)]} {
            lappend words $memory($key)
        } else {
            lappend words 00000000
        }
    }
    return [join [lreverse $words] ""]
}
"""


class IsmceMaskTest(unittest.TestCase):
    def test_unpacks_little_endian_and_discards_padding(self):
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory) / "mask_words.txt"
            dump.write_text("01010100\n00000001\n", encoding="ascii")
            expected = bytes((0, 1, 1, 1, 1))
            self.assertEqual(read_mask_words(dump, len(expected), fnv1a(expected)), expected)
            with self.assertRaisesRegex(ValueError, "hash"):
                read_mask_words(dump, len(expected), fnv1a(expected) ^ 1)

    def test_rejects_incomplete_dump(self):
        with tempfile.TemporaryDirectory() as directory:
            dump = Path(directory) / "mask_words.txt"
            dump.write_text("01010100\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "Tamanho"):
                read_mask_words(dump, 5, 0)


@unittest.skipIf(tkinter is None, "A simulação JTAG usa o interpretador Tcl do tkinter")
class IsmceTransportTest(unittest.TestCase):
    def simulate(self, folder, version, capture=None):
        try:
            tcl = tkinter.Tcl()
        except tkinter.TclError as error:
            self.skipTest(f"Tcl indisponível: {error}")
        tcl.eval(MOCK_JTAG)
        tcl.setvar("memory(0,0)", "5253434E")
        tcl.setvar("memory(0,1)", f"{version:08X}")
        tcl.setvar("memory(0,2)", "00000001")
        tcl.setvar("reads", 0)
        img_words = folder / "img_words.txt"
        img_words.write_text("11223344\n", encoding="ascii")
        mbox_in = folder / "mbox_in.txt"
        mbox_in.write_text("8 00000053\n9 0000000A\n", encoding="ascii")
        layout = mailbox_layout()
        args = [str(img_words), str(mbox_in), str(folder / "mbox_out.txt"),
                str(layout["WORDS"]), str(layout["MAGIC_VALUE"]), str(layout["COMMAND_RUN"]),
                "10", ""]
        if capture is not None:
            tcl.setvar("mask_length", len(capture))
            tcl.setvar("mask_words", tuple(f"{word:08X}" for word in rgb_to_words(capture)))
            keys = ("VERSION", "VERSION_VALUE", "STATUS", "MASK_OFFSET", "MASK_COUNT",
                    "MASK_DATA", "MASK_CHUNK_BYTES", "COMMAND_READ_MASK")
            args.extend([str(folder / "mask_words.txt"), *(str(layout[key]) for key in keys),
                         str(len(capture))])
        tcl.setvar("quartus(args)", tuple(args))
        tcl.call("source", str(TOOLS / "ismce_run.tcl"))
        self.assertEqual(tcl.getvar("memory(1,0)"), "11223344")
        return int(tcl.getvar("reads"))

    def test_capture_waits_for_previous_command_and_preserves_img(self):
        capture = bytes(index % 7 < 3 for index in range(83 * 10))
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.assertEqual(self.simulate(folder, version=3, capture=capture), 2)
            actual = read_mask_words(folder / "mask_words.txt", len(capture), fnv1a(capture))
            self.assertEqual(actual, capture)

    def test_legacy_firmware_still_runs_without_mask_export(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.assertEqual(self.simulate(folder, version=2), 0)
            with self.assertRaisesRegex(tkinter.TclError, "exit 1"):
                self.simulate(folder, version=2, capture=b"\x01")
            self.assertFalse((folder / "mask_words.txt").exists())


if __name__ == "__main__":
    unittest.main()
