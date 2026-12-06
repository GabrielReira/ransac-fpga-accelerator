/* Porta de teste no computador: MMIO fornecido pelo teste Python. */
#include "lane.h"
#include "poly.h"
#include <stdlib.h>
#include <string.h>
#ifdef LANE_CONSENSUS_ACCEL
#include "consensus_accel.h"
#endif
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

typedef uint32_t (*Read)(unsigned);
typedef void (*Write)(unsigned, uint32_t);
static Read read_hook;
static Write write_hook;
uint32_t accel_test_read(unsigned word) { return read_hook(word); }
void accel_test_write(unsigned word, uint32_t value) { write_hook(word, value); }
EXPORT void test_set_io(Read r, Write w) { read_hook = r; write_hook = w; }
EXPORT size_t test_hardware_models(void)
{
#ifdef LANE_CONSENSUS_ACCEL
    return consensus_accel_stats().hardware_models;
#else
    return 0;
#endif
}
EXPORT size_t test_software_models(void)
{
#ifdef LANE_CONSENSUS_ACCEL
    return consensus_accel_stats().software_models;
#else
    return 0;
#endif
}
EXPORT int test_fit(const Point *points, size_t count, const RansacConfig *config,
                    size_t *ids, LaneResult *result)
{
    size_t *candidate = malloc(count * sizeof(size_t));
    if (!candidate) return -1;
    RansacWorkspace workspace = {candidate, ids, count};
    int ok = ransac_fit(points, count, config, &workspace, result);
    free(candidate);
    return ok;
}
EXPORT int test_image(uint8_t *rgb, size_t width, size_t height, uint8_t *mask,
                      LaneResult *result, size_t *point_count)
{
    const size_t capacity = 4096;
    Point *points = malloc(capacity * sizeof(Point));
    size_t *ids = malloc(2 * capacity * sizeof(size_t));
    if (!points || !ids) { free(points); free(ids); return -1; }
    Image image = {width, height, rgb};
    BinaryMask binary = {width, height, mask};
    LaneConfig config = lane_default_config();
    LaneWorkspace workspace = {points, capacity, {ids, ids + capacity, capacity}};
    int status = lane_detect_rgb(&image, &binary, &config, &workspace, true, result, point_count);
    free(points);
    free(ids);
    return status;
}
EXPORT void test_prepare(const Point *points, size_t count)
{
#ifdef LANE_CONSENSUS_ACCEL
    consensus_accel_prepare(points, count);
#else
    (void)points; (void)count;
#endif
}
EXPORT int test_model(const Point *points, size_t count, const Poly *model,
                      lane_real threshold, const size_t sample[3], size_t *ids,
                      size_t *inliers)
{
#ifdef LANE_CONSENSUS_ACCEL
    if (consensus_accel_evaluate(model, threshold, sample, ids, inliers)) return 1;
#endif
    *inliers = 3;
    memcpy(ids, sample, 3 * sizeof(size_t));
    lane_real t2 = threshold * threshold;
    for (size_t i = 0; i < count; ++i) {
        if (i == sample[0] || i == sample[1] || i == sample[2]) continue;
        lane_real dx = points[i].x - poly_predict(model, points[i].y);
        if (dx * dx < t2) ids[(*inliers)++] = i;
    }
    return 0;
}
