#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""锁住 scene 的判别边界：过线稿是场景白描，同期 1.0 稿是复盘讲述。

校准样本是真实检测记录（data/cases.jsonl）：
  过线 0.0：L5 相亲 / L6 辞职 / W2 修车摊单场景
  未过线 1.0：同题复盘两版、评测稿、说明文、评论、宣传稿
复盘稿把具体合计堆到 34.2、抽象句占比压到 0 仍是 100%，所以本测试
锁的是「作者有没有站出来解释」，不是具体名词密度。
"""

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from transform import scene, scene_verdict  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("%s %s%s" % ("ok  " if cond else "FAIL", name,
                       ("  " + detail) if detail and not cond else ""))


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


LONGFORM = os.path.join(HERE, "longform")
PASSED = [
    ("L5_相亲_一次成型通过.txt", 0.0),
    ("L6_辞职_一次成型通过.txt", 0.0),
    ("W2_修车摊_单场景.txt", 0.0),
]

RETRO = """11月16日下午四点四十一，我把稿子粘进输入框。两秒后跳出一行数字：100%。
我把那串 JSON 复制进记事本，存成一个 txt。
晚上我坐在同一张桌子前，把稿子从头改到尾，动了十几处措辞。
这句话是错的。当时我没意识到。
两个版本字节数差九十来个。
所以检测器对同样的内容给出不同结果，说明它不稳定。
差别不在数量，差别在指称是否唯一。
结果出来时，我盯着两行数字看了很久。
我四轮改的是合同字段、审阅轮次、事实保真和断句规则。
我把两件事当成了一件。
总的来说，这些改法管的是稿子说得对不对，不是文本像不像有人写过。"""

SCENE = """那天下午我推车过去，闸有点松。
棚子里的矮桌翻过来靠在墙边，桌腿朝上。铁盒子放在桌上，盖子开着。
老陈蹲在地上捆一摞旧内胎，捆得很慢，一圈一圈地绕。
徒弟站在旁边，手插在兜里，看看这个看看那个，也不伸手。
我问他这是要走。他说晚上的车。
有个人推着车过来，说后胎没气。老陈站起来，看了徒弟一眼。
徒弟过去把车翻过来，摸了摸外胎，说扎了。
老陈没说话，又蹲回去捆内胎。
那个人问多少钱。徒弟说看扎哪儿，十块。那个人说上次五块。
老陈这时候说了一句，五块。
徒弟没吭声，低头把内胎扒出来。
补完了，那个人给五块，走了。徒弟把撬棍往桌上一放，声音有点响。
老陈把铁盒子盖上，递给徒弟，说这个给你，胶水别省。
徒弟接过去，说了声哦。
我推着车跟他错过去，闸的事没提。
他拎着两个蛇皮袋往路口走，走到一半回头看了一眼棚子，又走了。
桌腿放下来的时候磕在地上，一声闷响。
骑出去一百多米，闸还是松的。"""


def main():
    for fn, risk in PASSED:
        m = scene(read(os.path.join(LONGFORM, fn)))
        v = scene_verdict(m)
        check("%s 判为场景白描 (risk %.1f)" % (fn, risk), v["kind"] == "场景白描",
              str(m))
        check("%s 讲述句占比 <=12%%" % fn, m["讲述句占比"] <= 12.0,
              str(m["讲述句占比"]))
        check("%s 他者反应 >=3" % fn, m["他者反应句"] >= 3,
              str(m["他者反应句"]))
        check("%s 结尾不收束" % fn, not m["结尾收束"])

    mr = scene(RETRO)
    vr = scene_verdict(mr)
    check("复盘稿判为复盘讲述", vr["kind"] == "复盘讲述" and not vr["ok"])
    check("复盘稿讲述句占比明显更高", mr["讲述句占比"] > 12.0,
          str(mr["讲述句占比"]))
    check("复盘稿他者反应为 0", mr["他者反应句"] == 0, str(mr["他者反应句"]))
    check("复盘稿列出讲述句样例", bool(mr["讲述样例"]))
    check("复盘稿缺口含删解释指令",
          any("删掉解释" in g for g in vr["gap"]), str(vr["gap"]))
    check("复盘稿缺口含补他者指令",
          any("在场的人" in g for g in vr["gap"]), str(vr["gap"]))
    check("复盘稿识别高危稿务题材", mr["稿务自指"] >= 3, str(mr["稿务自指"]))

    ms = scene(SCENE)
    check("纯场景片段判为场景白描", scene_verdict(ms)["kind"] == "场景白描",
          str(ms))
    check("纯场景片段他者反应充足", ms["他者反应句"] >= 3, str(ms["他者反应句"]))

    # 回归：叙事里的动作/对话不得被议论词表误伤
    action_only = ("司机摇下窗户，按了一声喇叭，问能不能过。\n"
                   "他把车往前提了半米，喇叭又按了一声，短了一点。")
    ma = scene(action_only)
    check("对话中的「能不能」不误判为讲述", ma["讲述句"] == 0, str(ma["讲述样例"]))
    check("「往前提了半米」不误判为抽象议论", ma["讲述句"] == 0, str(ma["讲述样例"]))

    closing = SCENE + "\n总之，这件事说明工具改的不是检测器看的东西。"
    mc = scene(closing)
    check("结尾收束被识别", mc["结尾收束"])
    check("结尾收束导致不达标", not scene_verdict(mc)["ok"])

    no_place = "\n".join(s for s in SCENE.splitlines()
                         if not any(w in s for w in
                                    ("腿上", "桌上", "桌腿", "地上", "椅子上", "墙边", "朝上")))
    check("去掉位置细节后唯一指称下降",
          scene(no_place)["唯一指称"] < ms["唯一指称"],
          "%d vs %d" % (scene(no_place)["唯一指称"], ms["唯一指称"]))

    # CLI 门禁：--json 可机读、--strict 用退出码拦住复盘稿
    tmp = os.path.join(HERE, "_scene_tmp.txt")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(RETRO)
        script = os.path.join(ROOT, "scripts", "transform.py")
        out = subprocess.run([sys.executable, script, "scene", tmp, "--json"],
                             capture_output=True, text=True, encoding="utf-8")
        payload = json.loads(out.stdout)
        check("CLI --json 返回 metrics/verdict", "metrics" in payload and "verdict" in payload)
        check("CLI --json 判定复盘讲述", payload["verdict"]["kind"] == "复盘讲述")
        strict = subprocess.run([sys.executable, script, "scene", tmp, "--strict"],
                                capture_output=True, text=True, encoding="utf-8")
        check("CLI --strict 复盘稿退出码 1", strict.returncode == 1,
              str(strict.returncode))
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(SCENE)
        ok = subprocess.run([sys.executable, script, "scene", tmp, "--strict"],
                            capture_output=True, text=True, encoding="utf-8")
        check("CLI --strict 场景稿退出码 0", ok.returncode == 0, str(ok.returncode))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    buf = io.StringIO()
    with redirect_stdout(buf):
        from transform import print_scene
        print_scene(mr, vr)
    check("人读报告含改法与路线限定",
          "删掉解释" in buf.getvalue() and "product_facts" in buf.getvalue())

    print("\n%d passed, %d failed" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
