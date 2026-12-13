#ifndef ATTITUDE_H
#define ATTITUDE_H


void att_init(void);
void att_update(float dt,
                float gx, float gy, float gz,
                float ax, float ay, float az);
void att_rotate_body_to_world(float bx, float by, float bz,
                              float *wx, float *wy, float *wz);

void att_get_quat(float q[4]);
#endif