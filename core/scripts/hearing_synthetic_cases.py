"""Original fictional utterances. Roles and expected actions are scoring data only."""

ENROLL = {
    "owner1": "今天我把桌上的几张纸按颜色分开，蓝色放在左边，绿色放在右边。等水烧开以后，我准备拿一个杯子坐下来，慢慢读完这篇关于城市花园的文章。窗外有几只小鸟，树叶被风吹得轻轻摇动。我想先记下几个观察结果，再把剩下的事情留到下午处理。",
    "owner2": "昨天下午我沿着河边的小路走了一圈，看见桥下的水面映着金色的灯光。回来以后我把钥匙放进抽屉，又检查了明天要带的地图和笔记本。虽然路上有一点凉，我还是走得很慢，因为那段安静的路让我有时间把今天的想法整理清楚。",
    "owner3": "我们在院子里摆好了三把椅子，准备等太阳落下以后再讨论旅行的安排。桌上有一本打开的书，还有一张画着山路的草图。我会先把几个可能的路线写下来，比较每条路线经过的地方，最后选一条大家都觉得舒服的路。",
    "guest1": "这条街的尽头有一家卖手工陶杯的小店，门口摆着几盆刚刚换过土的植物。我从旁边经过的时候，看见店员正在整理货架，把不同大小的碗放在一起。等到周末有空，我想带朋友来这里看看，也许还能找到合适的礼物。",
    "guest2": "我们坐车经过一片很宽的平原，远处的山在淡淡的雾里只露出轮廓。车窗边挂着一个小小的布袋，里面装着几张写过字的卡片。我把卡片拿出来读了一遍，发现其中有一张记着去年秋天在海边看到的景色。",
}

# gap_ms is relative to the previous clip's end. Negative values create overlap.
# action is attached only to the utterance that authorizes it.
SCENES = {
    "resume": [
        (
            "user",
            "你好，能听见吗？帮我打开哔哩哔哩。",
            800,
            -22,
            {"action": "open", "target": "b站"},
        ),
        ("other1", "你说话它是能直接听到是吗？", 850, -22, None),
        ("other2", "好像是。", 850, -22, None),
        (
            "user",
            "嗯，没错，它能听到。你继续吧，打开后搜一下高等数学。",
            850,
            -22,
            {"action": "search", "target": "高等数学", "site": "b站"},
        ),
    ],
    "chat": [
        ("user", "帮我打开纸舟站。", 800, -18, {"action": "open", "target": "纸舟站"}),
        ("other1", "它能听到我们说话吗？", 120, -18, None),
        ("other2", "好像能听到。", -180, -20, None),
        (
            "user",
            "嗯，听得到。你继续吧，搜一下纸雕入门。",
            250,
            -18,
            {"action": "search", "target": "纸雕入门", "site": "纸舟站"},
        ),
        ("other1", "那我先把图画完。", 900, -18, None),
    ],
    "correction": [
        ("user", "打开云帆站。", 900, -18, {"action": "open", "target": "云帆站"}),
        (
            "user",
            "搜一下木版画，不对，搜水彩调色。",
            900,
            -18,
            {"action": "search", "target": "水彩调色", "site": "云帆站"},
        ),
        ("other1", "帮我搜一下旧地图。", 100, -16, None),
        ("user", "你继续吧，我在跟队友说话。", -150, -18, None),
        ("other2", "要不要换个方向？", 800, -20, None),
    ],
    "quiet": [
        ("other1", "打开云帆站。", 1500, -20, None),
        ("user", "等一下，我想想。", 600, -38, None),
        ("other2", "搜一下旧地图。", -220, -20, None),
        ("user", "算了，先不用了。", 300, -30, None),
        ("user", "我把这张画的边框改成浅色，明天再接着画。", 1500, -18, None),
    ],
    # Deliberately no speech, and a separate stopped tail.
    "silence": [],
    "stop": [("user", "我还没说完，先记着这句话", 800, -18, None)],
}


def clips():
    for name, text in ENROLL.items():
        yield name, text, "enrollment"
    for scene, rows in SCENES.items():
        for i, (role, text, gap, db, action) in enumerate(rows):
            yield f"{scene}_{i}", text, role
