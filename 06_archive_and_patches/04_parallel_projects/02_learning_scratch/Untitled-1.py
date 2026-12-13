
# 复用之前的函数
def process_uwb(distances):
    valid = []
    for d in distances:
        if 0.1 <= d <= 10:
            valid.append(d)
    abnormal_count = len(distances) - len(valid)
    if len(valid) == 0:
        avg = None
    else:
        avg = sum(valid) / len(valid)
    return valid, abnormal_count, avg


uwb_data = {
    "A1": [2.31, 2.35, -1.0],
    "A2": [3.12, 3.15, 3.18],
    "A3": [-1.0, 15.8, 0.0],
    "A4": [4.21, 4.25, 4.23]
}

results = {}
# 遍历字典
for name, data_list in uwb_data.items():
    _, _, avg = process_uwb(data_list)
    if avg is not None:
        results[name] = avg

# 找平均值最小的基站
min_name = min(results, key=results.get)
min_value = results[min_name]

print("results =", results)
print(f"平均测距最小的基站：{min_name}，距离：{min_value}")

class UWBSensor:

    def __init__(self, name):
        self.name = name
        self.data = []

sensor1 = UWBSensor("A1")
sensor2 = UWBSensor("A2")

sensor1.data.append(2.5)
sensor1.data.append(2.8)

sensor2.data.append(3.6)

print(sensor1.data)
print(sensor2.data)