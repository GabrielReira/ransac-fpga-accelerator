#include "consensus_accel.h"

#ifdef LANE_CONSENSUS_ACCEL
#include "io.h"
#include "system.h"
#include <math.h>

#define MAX_POINTS 4096u
#define SCALE 4294967296.0
#define READ(word) ((uint32_t)IORD(CONSENSUS_0_BASE, (word)))
#define WRITE(word, value) IOWR(CONSENSUS_0_BASE, (word), (value))

static bool ready;
static size_t point_count;
static double max_x, max_y;
static ConsensusAccelStats stats;

static bool to_fixed(double value, int64_t *fixed)
{
    if (!isfinite(value) || value < -32768.0 || value >= 32768.0) return false;
    *fixed = (int64_t)round(value * SCALE);
    return *fixed >= -INT64_C(140737488355328) &&
           *fixed <= INT64_C(140737488355327);
}

static void write_fixed(unsigned word, int64_t value)
{
    uint64_t bits = (uint64_t)value;
    WRITE(word, (uint32_t)bits);
    WRITE(word + 1, (uint32_t)(bits >> 32) & 0xffffu);
}

void consensus_accel_prepare(const Point *points, size_t count)
{
    ready = false;
    stats = (ConsensusAccelStats){0};
    point_count = count;
    max_x = max_y = 0;
    if (count < 3 || count > MAX_POINTS || READ(0) != UINT32_C(0x52414e53)) return;
    WRITE(1, 2); /* CLEAR aborta eventual execucao anterior. */
    for (size_t i = 0; i < count; ++i) {
        int64_t x;
        double y = (double)points[i].y;
        if (!to_fixed((double)points[i].x, &x) || !isfinite(y) ||
            y < -32768.0 || y > 32767.0 || y != floor(y)) return;
        max_x = fmax(max_x, fabs((double)points[i].x));
        max_y = fmax(max_y, fabs(y));
        WRITE(19, (uint32_t)i);
        write_fixed(20, x);
        WRITE(22, (uint16_t)(int16_t)y);
        WRITE(1, 4); /* LOAD_POINT; a memoria e reutilizada pelos modelos. */
    }
    WRITE(14, (uint32_t)count);
    WRITE(15, 1); /* Os tres pontos sorteados sao aceitos, como no C. */
    ready = (READ(2) & 9u) == 0;
}

bool consensus_accel_evaluate(const Poly *model, lane_real threshold,
                             const size_t sample[3], size_t *ids, size_t *inliers)
{
    int64_t a, b, c, t, margin;
    if (!ready || !to_fixed((double)model->a, &a) ||
        !to_fixed((double)model->b, &b) || !to_fixed((double)model->c, &c) ||
        !to_fixed((double)threshold, &t) || t <= 0) goto software;

    /* RTL usa Horner exato sobre coeficientes Q32 e y inteiro. O primeiro
       termo cobre a quantizacao de a,b,c,x,T. O segundo cobre os arredondamentos
       do Horner, da subtracao e da comparacao dx*dx < T*T em lane_real.
       Ha folga adicional para o calculo deste limite em double. */
    double magnitude = fabs((double)model->a) * max_y * max_y +
                       fabs((double)model->b) * max_y + fabs((double)model->c) + max_x;
    double bound = 0.5 * (max_y * max_y + max_y + 3.0) / SCALE +
                   16.0 * (double)LANE_REAL_EPSILON * (magnitude + (double)threshold);
    if (!to_fixed(ceil(bound * SCALE) / SCALE + 8.0 / SCALE, &margin)) goto software;
    write_fixed(4, a);
    write_fixed(6, b);
    write_fixed(8, c);
    write_fixed(10, t);
    write_fixed(12, margin);
    for (unsigned j = 0; j < 3; ++j) WRITE(16 + j, (uint32_t)sample[j]);
    WRITE(1, 1); /* START */
    for (size_t poll = 0; poll < point_count * 16 + 1000; ++poll) {
        uint32_t status = READ(2);
        if (status & 8u) break;
        if ((status & 3u) != 2u) continue;
        if (status & 4u) goto software; /* uncertain: reavaliar o modelo inteiro. */
        size_t n = 3;
        for (unsigned j = 0; j < 3; ++j) ids[j] = sample[j];
        for (size_t i = 0; i < point_count; ++i) {
            if (i == sample[0] || i == sample[1] || i == sample[2]) continue;
            WRITE(23, (uint32_t)i);
            uint32_t decision = READ(24);
            if (!(decision & 2u)) goto io_failure;
            if (decision & 1u) ids[n++] = i;
        }
        if (n != READ(3)) goto io_failure;
        *inliers = n;
        ++stats.hardware_models;
        return true;
    }
io_failure:
    WRITE(1, 2);
    ready = false; /* Evita repetir uma falha de hardware a cada tentativa. */
software:
    ++stats.software_models;
    return false;
}

ConsensusAccelStats consensus_accel_stats(void)
{
    return stats;
}
#endif
