import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("knowledge_mcp", Path(__file__).resolve().parents[1] / "knowledge_mcp.py")
mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp)
av = mcp.av


class ChooseBeforeReading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = av.VAULT = Path(tmp.name).resolve()
        for name, text in {
            "knowledge/topics/car.md": "---\n主题: 买车\n别名: 选车\n一句话: 在比较\n---\n\n## 现状\n\n看车现状\n\n## 下一步\n\n去试驾\n",
            "knowledge/topics/trip.md": "---\n主题: 台湾旅行\n---\n\n## 现状\n\n行程草稿\n",
            "knowledge/topics/hidden.md": "---\n主题: 秘密事\n---\n\n## 现状\n\n不能外传\n",
            "对话总结/loose.md": "---\n主题: 法语\n类别: 学习\n标题: 第一课\n---\n\n背单词\n",
            "config/config.json": "{\"language\": \"zh\"}",
        }.items():
            p = self.vault / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        av.write_json(self.vault / av.AREAS, {"买车": "汽车", "台湾旅行": "旅行", "秘密事": "只有秘密的大类"})
        av.write_json(self.vault / av.PRIVATE, ["秘密事"])

    def test_menu_names_without_content(self):
        menu = av.menu()
        for text in ["汽车", "买车", "旅行", "学习", "法语", "全部"]:
            self.assertIn(text, menu)
        for text in ["看车现状", "行程草稿", "背单词"]:
            self.assertNotIn(text, menu)
        self.assertIn("下一步", av.menu("汽车"))
        self.assertNotIn("去试驾", av.menu("汽车"))

    def test_reads_only_the_choice(self):
        part = av.read_chosen(names=["选车"], parts=["下一步"])
        self.assertIn("去试驾", part)
        self.assertNotIn("看车现状", part)
        self.assertNotIn("行程草稿", part)
        self.assertIn("行程草稿", av.read_chosen(areas=["旅行"]))
        everything = av.read_chosen(everything=True)
        for text in ["看车现状", "行程草稿", "背单词"]:
            self.assertIn(text, everything)
        with self.assertRaises(ValueError):
            av.read_chosen()
        with self.assertRaises(ValueError):
            av.read_chosen(names=["没有这个"])

    def test_outside_apps_never_see_private_topics(self):
        for listing in [mcp.list_topics(), mcp.list_topics("all")]:
            self.assertNotIn("秘密", listing)
        with self.assertRaises(ValueError) as error:
            mcp.list_topics("只有秘密的大类")
        self.assertNotIn("秘密事", str(error.exception))
        one = mcp.list_topics("汽车")
        self.assertIn("主题页/car.md", one)
        self.assertNotIn("trip.md", one)
        text = mcp.read_document("主题页/car.md", part="下一步")
        self.assertIn("去试驾", text)
        self.assertNotIn("看车现状", text)


if __name__ == "__main__":
    unittest.main()
