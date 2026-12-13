#include "../inc/attitude.h"
#include <math.h>


static float q0 = 1.0f, q1 = 0.0f, q2 = 0.0f, q3 = 0.0f;
static float exi = 0.0f,eyi = 0.0f,ezi = 0.0f;

void att_init(void)
{
    q0 = 1.0f;
    q1 = 0.0f;
    q2 = 0.0f;
    q3 = 0.0f;
    exi = 0.0f;
    eyi = 0.0f;
    ezi = 0.0f;
}

void att_update(float dt,float gx, float gy, float gz,float ax, float ay, float az)
{
    const float Kp = 0.5f;/* 比例增益，漂移大就调大 */
    const float Ki = 0.05f;/* 积分增益，积分大就调大 */
    const float halfT = 0.5f * dt;

    float norm, vx, vy, vz, ex, ey, ez;

    /* 加速度计归一化 */
    norm = sqrtf(ax * ax + ay * ay + az * az);
    if(norm > 1e-6f)
    {
        ax /= norm;
        ay /= norm;
        az /= norm;
    }
    else
    {
        ax = 0.0f;
        ay = 0.0f;
        az = 0.0f;
    }

    /* 由四元数估计的重力方向 */
    vx = 2.0f * (q1*q3 - q0*q2);
    vy = 2.0f * (q0*q1 + q2*q3);
    vz = q0*q0 - q1*q1 - q2*q2 + q3*q3;

    /* 叉积误差 */
    ex = ay*vz - az*vy;
    ey = az*vx - ax*vz;
    ez = ax*vy - ay*vx;

    /* 积分误差 */
    exi += Ki * ex * dt;
    eyi += Ki * ey * dt;
    ezi += Ki * ez * dt;

    /* 修正陀螺仪 */
    gx += Kp * ex + exi;
    gy += Kp * ey + eyi;
    gz += Kp * ez + ezi;

    /* 四元数微分 */
    q0 += halfT * (-q1*gx - q2*gy - q3*gz);
    q1 += halfT * ( q0*gx + q2*gz - q3*gy);
    q2 += halfT * ( q0*gy - q1*gz + q3*gx);
    q3 += halfT * ( q0*gz + q1*gy - q2*gx);

    /* 归一化 */
    norm = sqrtf(q0*q0 + q1*q1 + q2*q2 + q3*q3);
    q0 /= norm; q1 /= norm; q2 /= norm; q3 /= norm;


}

void att_rotate_body_to_world(float bx, float by, float bz,
                              float *wx, float *wy, float *wz)
{
    float r11 = q0*q0 + q1*q1 - q2*q2 - q3*q3;
    float r12 = 2.0f*(q1*q2 - q0*q3);
    float r13 = 2.0f*(q1*q3 + q0*q2);
    float r21 = 2.0f*(q1*q2 + q0*q3);
    float r22 = q0*q0 - q1*q1 + q2*q2 - q3*q3;
    float r23 = 2.0f*(q2*q3 - q0*q1);
    float r31 = 2.0f*(q1*q3 - q0*q2);
    float r32 = 2.0f*(q2*q3 + q0*q1);
    float r33 = q0*q0 - q1*q1 - q2*q2 + q3*q3;

    *wx = r11*bx + r12*by + r13*bz;
    *wy = r21*bx + r22*by + r23*bz;
    *wz = r31*bx + r32*by + r33*bz;
}

void att_get_quat(float q[4])
{
    q[0] = q0;
    q[1] = q1;
    q[2] = q2;
    q[3] = q3;
}
