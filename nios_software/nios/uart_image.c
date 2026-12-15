#include <stdint.h>
#include <string.h>
#include <limits.h>
#include <math.h>
#include "system.h"
#include "io.h"
#include "altera_avalon_uart_regs.h"
#include "altera_avalon_performance_counter.h"
#include "altera_avalon_pio_regs.h"
#include "sys/alt_alarm.h"
#include "entry.h"
#include "fnv1a.h"
#include "consensus_accel.h"
#include "lane_profile.h"

#if !defined(UART_SERIAL_0_BASE) || !defined(CONSENSUS_0_BASE) || !defined(PERF_COUNTER_BASE)
#error "Use o BSP de nios_consensus_accel com UART, acelerador e contador."
#endif
#if !defined(LANE_PROFILE) || defined(LANE_REAL_FLOAT)
#error "Compile este firmware com LANE_PROFILE e precisao double."
#endif
_Static_assert(sizeof(double) == 8, "O protocolo usa double IEEE 754 de 64 bits");

/* Protocolo e comandos: docs/etapa7_uart.md. Apenas uma imagem por vez.
 * Pedido A5 5A e resposta 5A A5; cabecalho cmd/u16 seq/u16 tamanho,
 * payload e CRC16-CCITT-FALSE (cabecalho + payload), little-endian.
 */
enum { MAX_PAYLOAD = 256, CHUNK = 240, HEADER = 5,
       HELLO = 1, BEGIN_IMAGE, IMAGE_DATA, PROCESS, READ_OUTPUT, CONFIGURE, READ_PROFILE };
enum { OK = 0, BAD_CRC, BAD_COMMAND, BAD_LENGTH, BAD_STATE, BAD_RANGE,
       PROCESS_ERROR, BAD_HASH, BAD_HARDWARE };
static uint8_t frame[HEADER + MAX_PAYLOAD + 2];
static uint8_t reply[MAX_PAYLOAD];
static uint16_t width, height;
static uint32_t received, rgb_size, expected_hash;
static int uploading, result_valid;
static uint64_t last_cycles[LANE_SECTION_COUNT + 1];
#ifdef LANE_CONSENSUS_ACCEL
enum { ACCEL_ENABLED = 1 };
#else
enum { ACCEL_ENABLED = 0 };
#endif

static uint16_t u16(const uint8_t *p)
{
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}
static uint32_t u32(const uint8_t *p)
{
    return (uint32_t)u16(p) | ((uint32_t)u16(p + 2) << 16);
}
static void put16(uint8_t *p, uint16_t x)
{
    p[0] = (uint8_t)x; p[1] = (uint8_t)(x >> 8);
}
static void put32(uint8_t *p, uint32_t x)
{
    put16(p, (uint16_t)x); put16(p + 2, (uint16_t)(x >> 16));
}
static uint16_t crc_byte(uint16_t crc, uint8_t byte)
{
    crc ^= (uint16_t)byte << 8;
    for (unsigned i = 0; i < 8; ++i)
        crc = (uint16_t)((crc << 1) ^ ((crc & 0x8000u) ? 0x1021u : 0));
    return crc;
}
static uint16_t crc16(const uint8_t *p, unsigned size)
{
    uint16_t crc = 0xffffu;
    for (unsigned i = 0; i < size; ++i) crc = crc_byte(crc, p[i]);
    return crc;
}
static void tx(uint8_t byte)
{
    while (!(IORD_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE) &
             ALTERA_AVALON_UART_STATUS_TRDY_MSK)) { }
    IOWR_ALTERA_AVALON_UART_TXDATA(UART_SERIAL_0_BASE, byte);
}
static void respond(uint8_t status, unsigned data_size)
{
    uint8_t header[HEADER];
    header[0] = frame[0] | 0x80u;
    header[1] = frame[1]; header[2] = frame[2];
    put16(header + 3, (uint16_t)(data_size + 1));
    uint16_t crc = crc16(header, HEADER);
    tx(0x5a); tx(0xa5);
    for (unsigned i = 0; i < HEADER; ++i) tx(header[i]);
    tx(status); crc = crc_byte(crc, status);
    for (unsigned i = 0; i < data_size; ++i) {
        tx(reply[i]); crc = crc_byte(crc, reply[i]);
    }
    tx((uint8_t)crc); tx((uint8_t)(crc >> 8));
}
static void process_command(void)
{
    const unsigned size = u16(frame + 3);
    const uint8_t *p = frame + HEADER;
    uint8_t status = OK;
    unsigned out = 0;
    if (crc16(frame, HEADER + size) != u16(p + size)) {
        respond(BAD_CRC, 0); return;
    }
    switch (frame[0]) {
    case HELLO:
        if (size != 0) { status = BAD_LENGTH; break; }
        if (IORD(CONSENSUS_0_BASE, 0) != UINT32_C(0x52414e53)) {
            status = BAD_HARDWARE; break;
        }
        memcpy(reply, "RIMG", 4); reply[4] = 1;
        put16(reply + 5, LANE_IMAGE_WIDTH);
        put16(reply + 7, LANE_IMAGE_HEIGHT);
        put16(reply + 9, CHUNK); reply[11] = sizeof(double); out = 12;
        break;
    case CONFIGURE: {
        if (size != 24) { status = BAD_LENGTH; break; }
        double threshold;
        memcpy(&threshold, p + 4, sizeof(threshold));
        double squared = threshold * threshold;
        if (!u32(p) || !isfinite(threshold) || threshold <= 0 ||
            !isfinite(squared) || squared == 0 || u32(p + 12) < 3 ||
            u32(p + 12) > LANE_MAX_POINTS || !u32(p + 20) ||
            u32(p + 20) > INT_MAX) { status = BAD_RANGE; break; }
        nios_lane_config.ransac = (RansacConfig){u32(p), threshold, u32(p + 12), u32(p + 16)};
        nios_lane_config.thickness = u32(p + 20);
        uploading = result_valid = 0; received = 0;
        reply[0] = ACCEL_ENABLED;
        put32(reply + 1, ALT_CPU_FREQ);
        memcpy(reply + 5, p, 24); out = 29;
        break;
    }
    case BEGIN_IMAGE:
        if (size != 8) { status = BAD_LENGTH; break; }
        if (!u16(p) || !u16(p + 2) || u16(p) > LANE_IMAGE_WIDTH ||
            u16(p + 2) > LANE_IMAGE_HEIGHT) { status = BAD_RANGE; break; }
        width = u16(p); height = u16(p + 2); expected_hash = u32(p + 4);
        received = 0; rgb_size = 3u * width * height;
        uploading = 1; result_valid = 0;
        put32(reply, rgb_size); out = 4;
        break;
    case IMAGE_DATA:
        if (size <= 4 || size > CHUNK + 4) { status = BAD_LENGTH; break; }
        if (!uploading) { status = BAD_STATE; break; }
        if (u32(p) != received || size - 4 > rgb_size - received) {
            status = BAD_RANGE; break;
        }
        memcpy(nios_rgb + received, p + 4, size - 4);
        received += size - 4; put32(reply, received); out = 4;
        break;
    case PROCESS: {
        if (size != 0) { status = BAD_LENGTH; break; }
        if (!uploading || received != rgb_size) { status = BAD_STATE; break; }
        if (fnv1a(nios_rgb, rgb_size) != expected_hash) { status = BAD_HASH; break; }
        uploading = 0; result_valid = 0;
        PERF_RESET(PERF_COUNTER_BASE);
        IOWR_ALTERA_AVALON_PIO_DATA(LED_PIO_BASE, 0xff);
        PERF_START_MEASURING(PERF_COUNTER_BASE);
        LaneStatus lane_status = nios_process_rgb_size(width, height);
        PERF_STOP_MEASURING(PERF_COUNTER_BASE);
        IOWR_ALTERA_AVALON_PIO_DATA(LED_PIO_BASE, 0);
        last_cycles[0] = perf_get_total_time((void *)PERF_COUNTER_BASE);
        for (unsigned i = 1; i <= LANE_SECTION_COUNT; ++i)
            last_cycles[i] = perf_get_section_time((void *)PERF_COUNTER_BASE, i);
        uint64_t cycles = last_cycles[0];
        if (lane_status != LANE_OK) {
            status = PROCESS_ERROR; put32(reply, lane_status); out = 4; break;
        }
        ConsensusAccelStats stats = {0, 0};
#ifdef LANE_CONSENSUS_ACCEL
        if (nios_point_count >= nios_lane_config.ransac.min_inliers)
            stats = consensus_accel_stats();
#else
        stats.software_models = perf_get_num_starts((void *)PERF_COUNTER_BASE,
                                                   LANE_SECTION_CONSENSUS);
#endif
        reply[0] = nios_lane_result.found;
        const uint32_t values[] = {(uint32_t)nios_point_count,
            (uint32_t)nios_lane_result.inlier_count, (uint32_t)stats.hardware_models,
            (uint32_t)stats.software_models, expected_hash,
            fnv1a(nios_lane_mask, (size_t)width * height), fnv1a(nios_rgb, rgb_size)};
        for (unsigned i = 0; i < 7; ++i) put32(reply + 1 + 4 * i, values[i]);
        const double reals[] = {nios_lane_result.poly.a, nios_lane_result.poly.b,
            nios_lane_result.poly.c, nios_lane_result.mean_squared_error,
            nios_lane_result.y_min, nios_lane_result.y_max};
        memcpy(reply + 29, reals, sizeof(reals));
        put32(reply + 77, (uint32_t)cycles);
        put32(reply + 81, (uint32_t)(cycles >> 32));
        out = 85; result_valid = 1;
        break;
    }
    case READ_OUTPUT: {
        if (size != 7) { status = BAD_LENGTH; break; }
        if (!result_valid) { status = BAD_STATE; break; }
        const uint32_t offset = u32(p + 1), count = u16(p + 5);
        const uint32_t pixels = (uint32_t)width * height;
        const uint32_t total = p[0] == 0 ? (pixels + 7) / 8 : rgb_size;
        if (p[0] > 1 || count == 0 || count > CHUNK || offset > total ||
            count > total - offset) { status = BAD_RANGE; break; }
        for (unsigned i = 0; i < count; ++i) {
            if (p[0] == 1) reply[i] = nios_rgb[offset + i];
            else {
                uint8_t bits = 0;
                for (unsigned bit = 0; bit < 8; ++bit) {
                    uint32_t pixel = (offset + i) * 8 + bit;
                    if (pixel < pixels && nios_lane_mask[pixel]) bits |= 1u << bit;
                }
                reply[i] = bits;
            }
        }
        out = count;
        break;
    }
    case READ_PROFILE:
        if (size != 0) { status = BAD_LENGTH; break; }
        if (!result_valid) { status = BAD_STATE; break; }
        reply[0] = ACCEL_ENABLED;
        put32(reply + 1, ALT_CPU_FREQ);
        for (unsigned i = 0; i <= LANE_SECTION_COUNT; ++i) {
            put32(reply + 5 + 8 * i, (uint32_t)last_cycles[i]);
            put32(reply + 9 + 8 * i, (uint32_t)(last_cycles[i] >> 32));
        }
        out = 5 + 8 * (LANE_SECTION_COUNT + 1);
        break;
    default: status = BAD_COMMAND; break;
    }
    respond(status, out);
}

int main(void)
{
    unsigned sync = 0, used = 0, target = HEADER;
    uint32_t last_tick = alt_nticks();
    const uint32_t errors = ALTERA_AVALON_UART_STATUS_PE_MSK |
        ALTERA_AVALON_UART_STATUS_FE_MSK | ALTERA_AVALON_UART_STATUS_BRK_MSK |
        ALTERA_AVALON_UART_STATUS_ROE_MSK | ALTERA_AVALON_UART_STATUS_TOE_MSK;
    IOWR_ALTERA_AVALON_PIO_DATA(LED_PIO_BASE, 0);
    IOWR_ALTERA_AVALON_UART_CONTROL(UART_SERIAL_0_BASE, 0);
    IOWR_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE, 0);
    for (;;) {
        uint32_t now = alt_nticks();
        if (sync && now - last_tick > 2u * alt_ticks_per_second()) {
            sync = used = 0; target = HEADER;
        }
        uint32_t s = IORD_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE);
        if (s & errors) {
            if (s & ALTERA_AVALON_UART_STATUS_RRDY_MSK)
                (void)IORD_ALTERA_AVALON_UART_RXDATA(UART_SERIAL_0_BASE);
            IOWR_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE, 0);
            sync = used = 0; target = HEADER; continue;
        }
        if (!(s & ALTERA_AVALON_UART_STATUS_RRDY_MSK)) continue;
        uint8_t byte = (uint8_t)IORD_ALTERA_AVALON_UART_RXDATA(UART_SERIAL_0_BASE);
        last_tick = now;
        if (sync == 0) { if (byte == 0xa5) sync = 1; continue; }
        if (sync == 1) { sync = byte == 0x5a ? 2 : (byte == 0xa5); continue; }
        frame[used++] = byte;
        if (used == HEADER) {
            unsigned size = u16(frame + 3);
            if (size > MAX_PAYLOAD) { sync = used = 0; target = HEADER; continue; }
            target = HEADER + size + 2;
        }
        if (used == target) {
            process_command(); sync = used = 0; target = HEADER;
        }
    }
}
