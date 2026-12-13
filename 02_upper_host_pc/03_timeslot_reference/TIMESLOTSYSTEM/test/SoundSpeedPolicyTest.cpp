#include "../inc/GatewayResource.h"

#include <cmath>
#include <iostream>
#include <vector>

static bool near(float actual, float expected)
{
    return std::fabs(actual - expected) < 0.05f;
}

int main()
{
    GatewayResource resource;
    resource.PreConfigBaseStation(0x0001, 0, 0.0f, 0.0f, 0.0f);
    resource.PreConfigBaseStation(0x0002, 1, 3.4f, 0.0f, 0.0f);
    resource.PreConfigBaseStation(0x0003, 2, 0.0f, 3.6f, 0.0f);
    resource.CalcNeighbors();
    const std::vector<uint16_t> group{0x0001, 0x0002, 0x0003};

    // No measurement: use the configured fallback.
    if (!near(resource.CalcBsSpeed(0x0001, group), 345.0f)) {
        std::cerr << "FAIL: no valid samples should use 345 m/s\n";
        return 1;
    }

    // One valid and one below range: use only the valid sample.
    resource.UpdateSoundMeasure(0x0001, 0x0002, 9714);  // about 350 m/s
    resource.UpdateSoundMeasure(0x0001, 0x0003, 10800); // about 333 m/s
    if (!near(resource.CalcBsSpeed(0x0001, group), 3.4f / 0.009714f)) {
        std::cerr << "FAIL: one valid sample should be used alone\n";
        return 1;
    }

    // Both outside 340..360: neither may influence the fallback.
    resource.UpdateSoundMeasure(0x0001, 0x0002, 10500); // about 324 m/s
    resource.UpdateSoundMeasure(0x0001, 0x0003, 9700);  // about 371 m/s
    if (!near(resource.CalcBsSpeed(0x0001, group), 345.0f)) {
        std::cerr << "FAIL: two invalid samples should use 345 m/s\n";
        return 1;
    }

    // Exact range endpoints are accepted and averaged.
    resource.UpdateSoundMeasure(0x0001, 0x0002, 10000); // 340 m/s
    resource.UpdateSoundMeasure(0x0001, 0x0003, 10000); // 360 m/s
    if (!near(resource.CalcBsSpeed(0x0001, group), 350.0f)) {
        std::cerr << "FAIL: valid endpoints should average to 350 m/s\n";
        return 1;
    }
    return 0;
}
