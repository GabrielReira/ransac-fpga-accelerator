#include <stdint.h>
#include "system.h"
#include "io.h"
#include "altera_avalon_uart_regs.h"

#if !defined(UART_SERIAL_0_BASE) || !defined(CONSENSUS_0_BASE)
#error "Gere o BSP do sistema nios_consensus_accel com UART e acelerador."
#endif

/* Protocolo binario: 9 bytes por pedido e resposta, little-endian.
 * Pedido:   A5, sequencia, operacao, palavra, valor[4], CRC8.
 * Resposta: 5A, sequencia, status,   palavra, valor[4], CRC8.
 * Operacoes: 1=ler, 2=escrever. CRC8: polinomio 0x07, inicial zero.
 * Status: 0=OK, 1=CRC invalido, 2=operacao invalida, 3=registro invalido.
 * O status do protocolo nao substitui os flags do acelerador na palavra 2.
 */
enum { FRAME_SIZE = 9, OP_READ = 1, OP_WRITE = 2 };

static uint8_t crc8(const uint8_t *bytes, unsigned count)
{
    uint8_t crc = 0;
    for (unsigned i = 0; i < count; ++i) {
        crc ^= bytes[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (uint8_t)((crc << 1) ^ ((crc & 0x80u) ? 0x07u : 0u));
    }
    return crc;
}

static uint32_t decode_u32(const uint8_t *bytes)
{
    return (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) |
           ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
}

static void process_frame(const uint8_t *request, uint8_t *response)
{
    uint8_t operation = request[2];
    uint8_t word = request[3];
    uint8_t status = 0;
    uint32_t value = 0;

    if (crc8(request, FRAME_SIZE - 1) != request[FRAME_SIZE - 1])
        status = 1;
    else if (operation != OP_READ && operation != OP_WRITE)
        status = 2;
    else if ((operation == OP_READ && word > 24) ||
             (operation == OP_WRITE && word != 1 && (word < 4 || word > 23)))
        status = 3;
    else if (operation == OP_READ)
        value = IORD(CONSENSUS_0_BASE, word);
    else {
        value = decode_u32(request + 4);
        IOWR(CONSENSUS_0_BASE, word, value);
    }

    response[0] = 0x5A;
    response[1] = request[1];
    response[2] = status;
    response[3] = word;
    for (unsigned i = 0; i < 4; ++i)
        response[4 + i] = (uint8_t)(value >> (8u * i));
    response[8] = crc8(response, FRAME_SIZE - 1);
}

static void send_frame(const uint8_t *frame)
{
    for (unsigned i = 0; i < FRAME_SIZE; ++i) {
        while (!(IORD_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE) &
                 ALTERA_AVALON_UART_STATUS_TRDY_MSK)) {
        }
        IOWR_ALTERA_AVALON_UART_TXDATA(UART_SERIAL_0_BASE, frame[i]);
    }
}

int main(void)
{
    uint8_t request[FRAME_SIZE];
    uint8_t response[FRAME_SIZE];
    unsigned received = 0;
    uint32_t idle_polls = 0;
    const uint32_t receive_errors = ALTERA_AVALON_UART_STATUS_PE_MSK |
        ALTERA_AVALON_UART_STATUS_FE_MSK | ALTERA_AVALON_UART_STATUS_BRK_MSK |
        ALTERA_AVALON_UART_STATUS_ROE_MSK | ALTERA_AVALON_UART_STATUS_TOE_MSK;

    /* Este firmware controla a UART por polling. Nao usar simultaneamente
     * read/write/printf do HAL nessa UART; mantenha stdin/stdout na JTAG.
     * O BSP inicializa o hardware; aqui desabilitamos as interrupcoes UART.
     */
    IOWR_ALTERA_AVALON_UART_CONTROL(UART_SERIAL_0_BASE, 0);
    IOWR_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE, 0);

    for (;;) {
        uint32_t uart_status = IORD_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE);
        if (uart_status & receive_errors) {
            if (uart_status & ALTERA_AVALON_UART_STATUS_RRDY_MSK)
                (void)IORD_ALTERA_AVALON_UART_RXDATA(UART_SERIAL_0_BASE);
            IOWR_ALTERA_AVALON_UART_STATUS(UART_SERIAL_0_BASE, 0);
            received = 0;
            idle_polls = 0;
            continue;
        }
        if (!(uart_status & ALTERA_AVALON_UART_STATUS_RRDY_MSK)) {
            /* Descarta um pacote abandonado. Limite de polls, nao de tempo;
             * em repouso, sem pacote iniciado, pode aguardar indefinidamente.
             */
            if (received && ++idle_polls >= 1000000u) {
                received = 0;
                idle_polls = 0;
            }
            continue;
        }

        idle_polls = 0;
        uint8_t byte = (uint8_t)IORD_ALTERA_AVALON_UART_RXDATA(UART_SERIAL_0_BASE);
        if (received == 0 && byte != 0xA5)
            continue;
        request[received++] = byte;
        if (received == FRAME_SIZE) {
            process_frame(request, response);
            received = 0;
            send_frame(response);
        }
    }
}
