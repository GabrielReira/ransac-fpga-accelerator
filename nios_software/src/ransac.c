#include "ransac.h"
#ifdef LANE_CONSENSUS_ACCEL
#include "consensus_accel.h"
#endif

#include "lane_profile.h"
#include "poly.h"
#include <math.h>
#include <string.h>

/* PRNG local e deterministico. Nao depende de rand() nem de estado global. */
static uint32_t random_u32(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return x;
}

static size_t random_index(uint32_t *state, size_t count)
{
    uint32_t bound = (uint32_t)count;
    uint32_t cutoff = (uint32_t)(-bound) % bound;
    uint32_t value;
    do {
        value = random_u32(state);
    } while (value < cutoff);
    return value % bound;
}

RansacConfig ransac_default_config(void)
{
    return (RansacConfig){1000, 1.0, 50, 42};
}

bool ransac_fit(const Point *points, size_t count, const RansacConfig *config,
                RansacWorkspace *workspace, LaneResult *result)
{
    if (result == NULL) {
        return false;
    }
    *result = (LaneResult){0};
    if (config == NULL || workspace == NULL || config->iterations == 0 ||
        config->min_inliers < 3 || !isfinite(config->threshold) ||
        config->threshold <= 0 || count > UINT32_MAX ||
        (count > 0 && points == NULL)) {
        return false;
    }
    /* Configuracao em pixels; calcula o quadrado apenas uma vez por chamada. */
    lane_real threshold_squared = config->threshold * config->threshold;
    if (!isfinite(threshold_squared) || threshold_squared == 0) {
        return false;
    }
    if (count < 3 || count < config->min_inliers) {
        return true;
    }
    if (workspace->capacity < count || workspace->candidate_ids == NULL ||
        workspace->best_ids == NULL || workspace->candidate_ids == workspace->best_ids) {
        return false;
    }
    for (size_t i = 0; i < count; ++i) {
        if (!isfinite(points[i].x) || !isfinite(points[i].y)) {
            return false;
        }
    }

#ifdef LANE_CONSENSUS_ACCEL
    consensus_accel_prepare(points, count);
#endif
    uint32_t state = config->seed == 0 ? UINT32_C(0x6d2b79f5) : config->seed;
    for (size_t iteration = 0; iteration < config->iterations; ++iteration) {
        LANE_PROFILE_BEGIN(LANE_SECTION_SAMPLE);
        size_t sample[3];
        sample[0] = random_index(&state, count);
        do {
            sample[1] = random_index(&state, count);
        } while (sample[1] == sample[0]);
        do {
            sample[2] = random_index(&state, count);
        } while (sample[2] == sample[0] || sample[2] == sample[1]);
        LANE_PROFILE_END(LANE_SECTION_SAMPLE);

        Poly candidate;
        LANE_PROFILE_BEGIN(LANE_SECTION_MODEL);
        bool fitted = poly_fit(points, sample, 3, &candidate);
        LANE_PROFILE_END(LANE_SECTION_MODEL);
        if (!fitted) {
            continue;
        }
        LANE_PROFILE_BEGIN(LANE_SECTION_CONSENSUS);
        size_t inliers;
#ifdef LANE_CONSENSUS_ACCEL
        if (!consensus_accel_evaluate(&candidate, config->threshold, sample,
                                      workspace->candidate_ids, &inliers))
#endif
        {
            inliers = 3;
            memcpy(workspace->candidate_ids, sample, sizeof(sample));
            /* Caminho original: P1 e fallback numerico da P2. */
            for (size_t i = 0; i < count; ++i) {
                if (i == sample[0] || i == sample[1] || i == sample[2]) {
                    continue;
                }
                lane_real dx = points[i].x - poly_predict(&candidate, points[i].y);
                if (dx * dx < threshold_squared) {
                    workspace->candidate_ids[inliers++] = i;
                }
            }
        }
        LANE_PROFILE_END(LANE_SECTION_CONSENSUS);
        if (inliers < config->min_inliers) {
            continue;
        }
        /* Como no Python: ajusta uma vez sobre o consenso, sem reclassifica-lo. */
        Poly consensus_model;
        LANE_PROFILE_BEGIN(LANE_SECTION_REFINE);
        fitted = poly_fit(points, workspace->candidate_ids, inliers, &consensus_model);
        LANE_PROFILE_END(LANE_SECTION_REFINE);
        if (!fitted) {
            continue;
        }
        LANE_PROFILE_BEGIN(LANE_SECTION_ERROR);
        lane_real error = 0;
        lane_real low = INFINITY, high = -INFINITY;
        for (size_t i = 0; i < inliers; ++i) {
            Point point = points[workspace->candidate_ids[i]];
            lane_real dx = point.x - poly_predict(&consensus_model, point.y);
            error += dx * dx;
            low = lane_fmin(low, point.y);
            high = lane_fmax(high, point.y);
        }
        error /= (lane_real)inliers;
        if (isfinite(error) && (!result->found || inliers > result->inlier_count ||
            (inliers == result->inlier_count && error < result->mean_squared_error))) {
            *result = (LaneResult){true, consensus_model, inliers, error, low, high};
            memcpy(workspace->best_ids, workspace->candidate_ids,
                   inliers * sizeof(*workspace->best_ids));
        }
        LANE_PROFILE_END(LANE_SECTION_ERROR);
    }
    return true;
}
