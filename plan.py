import requests
import json
import text2audio
import os
import time


def audio():
    path2 = "output1.mp3"  # 在capture函数内部，每合成一次语音后使用41
    os.system('mplayer %s' % path2)


def get_route_info(origin, destination1, api_key):
    """
    获取从起点到终点的路线信息，包括总距离、预计时间和详细步骤。

    参数:
    origin (str): 起点的经纬度坐标，格式为 "经度,纬度"。
    destination (str): 终点的经纬度坐标，格式为 "经度,纬度"。
    api_key (str): 高德地图API的密钥。

    返回:
    None
    """

    def geocode(address):
        # 将地名转换为经纬度

        url = f"https://restapi.amap.com/v3/geocode/geo?address={address}&key={api_key}"  # 构造申请URL
        response = requests.get(url)
        data = json.loads(response.text)
        if data['status'] == '1' and data['info'] == 'OK':
            geocodes = data['geocodes']
            if geocodes:
                location = geocodes[0]['location']
                return location
            else:
                print("未找到对应的地理编码信息")
                return None
        else:
            print("API调用失败:", data['info'])
            return None

    destination = geocode(destination1)
    # 构造请求URL
    url = f"https://restapi.amap.com/v3/direction/walking?origin={origin}&destination={destination}&key={api_key}"

    try:
        # 发送GET请求
        response = requests.get(url)
        # 解析返回的JSON数据
        data = json.loads(response.text)
        print(json.dumps(data, indent=4, ensure_ascii=False))  # 打印完整的响应数据

        # 检查API响应状态
        if data['status'] == '1' and data['info'] == 'ok':
            # 提取路线信息
            route = data['route']
            path = route['paths'][0]  # 获取第一条路径

            # 提取距离和耗时
            distance = path['distance']
            duration = path['duration']

            # 提取步骤信息
            steps = path['steps']
            t = eval(duration)
            # 初始化语音引擎
            print(f"从当前所在位置到{destination1}的总距离为{distance}米，预计时间为{duration}秒。")



            # 播报总距离和预计时间

            # 播报详细步骤
            for step in steps:
                instruction = step['instruction']
                distance = step['distance']
                duration = step['duration']

                print(f"{instruction}，距离为{distance}米，耗时为{duration}秒。")


                return t
        else:
            print("API调用失败:", data['info'])
    except Exception as e:
        print("Error occurred:", e)


# 示例使用
api_key = '887676ac3e7ece8752f27f178fa7c276'  # 高德地图API密钥
origin = '126.631115,45.741465'  # 一校区
destination = '哈工大二校区'  # 二校区
while True:
    get_route_info(origin, destination, api_key)
    time.sleep(1)
