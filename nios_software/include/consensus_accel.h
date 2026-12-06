#ifndef CONSENSUS_ACCEL_H
#define CONSENSUS_ACCEL_H

#include "lane_types.h"

/* Um unico acelerador, usado sequencialmente pelo pipeline do Nios II. */
typedef struct {
    size_t hardware_models;
    size_t software_models;
} ConsensusAccelStats;

void consensus_accel_prepare(const Point *points, size_t count);
/* false pede que o chamador execute o consenso original em software. */
bool consensus_accel_evaluate(const Poly *model, lane_real threshold,
                             const size_t sample[3], size_t *ids, size_t *inliers);
ConsensusAccelStats consensus_accel_stats(void);

#endif
