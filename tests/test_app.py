import copy
import json
import sqlite3
import tempfile
import tkinter as tk
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import app
from PIL import Image


class WorkspaceSandboxTests(unittest.TestCase):
    def test_settings_dialog_scrolls_and_keeps_save_controls_visible(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = tk.Tk()
            root.geometry("800x700+20+20")
            saved = []
            try:
                config = copy.deepcopy(app.DEFAULT_SETTINGS)
                config["workspace_dir"] = temp_dir
                dialog = app.SettingsDialog(root, config, lambda value: saved.append(value))
                dialog.geometry("620x560+40+40")
                dialog.update()
                scroll_region = dialog.settings_canvas.bbox("all")
                self.assertIsNotNone(scroll_region)
                self.assertGreater(scroll_region[3], dialog.settings_canvas.winfo_height())

                buttons = {}
                pending = [dialog]
                while pending:
                    widget = pending.pop()
                    pending.extend(widget.winfo_children())
                    if isinstance(widget, tk.Button):
                        buttons[widget.cget("text")] = widget
                for label in ("应用", "保存并关闭", "取消"):
                    self.assertIn(label, buttons)
                    button = buttons[label]
                    self.assertLessEqual(
                        button.winfo_rooty() + button.winfo_height(),
                        dialog.winfo_rooty() + dialog.winfo_height(),
                    )

                footer_y = buttons["应用"].winfo_rooty()
                dialog.settings_canvas.yview_moveto(1.0)
                dialog.update()
                self.assertEqual(buttons["应用"].winfo_rooty(), footer_y)
                self.assertFalse(hasattr(dialog, "heartbeat_minutes"))
                dialog.daily_token_budget.delete(0, "end")
                dialog.daily_token_budget.insert(0, "1500000")
                dialog.save(close_after=False)
                self.assertEqual(saved[-1]["daily_token_budget"], 1_500_000)
                self.assertIn("已保存", dialog.save_status.cget("text"))
            finally:
                try:
                    dialog.destroy()
                except (UnboundLocalError, tk.TclError):
                    pass
                root.destroy()

    def test_settings_round_trip_keeps_encrypted_api_key(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["characters"]["deepseek"]["api_key"] = "round-trip-secret"
            with patch("app.SETTINGS_PATH", path):
                app.save_settings(config)
                loaded = app.load_settings()
            self.assertEqual(loaded["characters"]["deepseek"]["api_key"], "round-trip-secret")
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("round-trip-secret", raw)
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_old_proactive_limits_are_removed_from_saved_settings(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "settings.json"
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config.update({
                "proactive_min_minutes": 45,
                "proactive_max_minutes": 180,
                "proactive_daily_limit": 5,
                "quiet_hours_start": 0,
                "quiet_hours_end": 8,
            })
            with patch("app.SETTINGS_PATH", path):
                app.save_settings(config)
            saved = json.loads(path.read_text(encoding="utf-8"))
            for key in app.DEPRECATED_PROACTIVE_LIMIT_KEYS:
                self.assertNotIn(key, saved)

    def test_existing_message_database_migrates_for_attachments(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "legacy.db"
            db = sqlite3.connect(path)
            try:
                db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, character TEXT, role TEXT, content TEXT, created_at TEXT)")
                db.execute("INSERT INTO messages VALUES (1, 'deepseek', 'user', '旧消息', '2026-01-01T00:00:00')")
                db.commit()
            finally:
                db.close()
            store = app.ChatStore(path)
            restored = store.recent_messages("deepseek")[0]
            self.assertEqual(restored["attachments"], [])
            self.assertEqual(restored["created_at"], "2026-01-01T00:00:00")

    def test_image_attachment_persists_and_becomes_multimodal_input(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(root / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            folder = root / "deepseek" / "attachments"
            folder.mkdir(parents=True, exist_ok=True)
            image_path = folder / "sample.png"
            Image.new("RGB", (24, 16), "blue").save(image_path)
            attachment = {"path": "attachments/sample.png", "name": "sample.png", "mime": "image/png"}
            store.add_message("deepseek", "user", "看看这个", [attachment])
            history = store.recent_messages("deepseek")
            self.assertEqual(history[0]["attachments"][0]["path"], "attachments/sample.png")
            converted = client._deepseek_messages(history)
            self.assertEqual(converted[0]["content"][0]["type"], "text")
            self.assertIn("[消息时间：", converted[0]["content"][0]["text"])
            self.assertTrue(converted[0]["content"][0]["text"].endswith("看看这个"))
            self.assertTrue(converted[0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_clock_tool_and_historical_timestamps_give_real_time_context(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            store.add_message("deepseek", "user", "一会儿见")
            client = app.CompanionClient(config, store, "deepseek")

            result = client.execute_tool("inspect_current_time", {})
            self.assertIn("当前本地时间", result)
            self.assertIn("星期", result)
            self.assertIn("时区", result)
            self.assertIn("距用户上一条消息", result)

            history = store.recent_messages("deepseek")
            converted = client._deepseek_messages(history)
            self.assertRegex(converted[0]["content"], r"^\[消息时间：\d{4}年\d{2}月\d{2}日 \d{2}:\d{2}:\d{2}\]")
            schemas = {item["function"]["name"] for item in client.tool_schemas()}
            self.assertIn("inspect_current_time", schemas)

    def test_resident_can_choose_or_pause_own_autonomy_cadence(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")

            changed = client.execute_tool(
                "set_own_autonomy_cadence",
                {"enabled": True, "minutes": 7, "reason": "我想七分钟后再看看。"},
            )
            self.assertIn("每 7 分钟", changed)
            cadence_path = Path(temp_dir) / "deepseek" / "autonomy" / "cadence.json"
            self.assertEqual(json.loads(cadence_path.read_text(encoding="utf-8"))["minutes"], 7)

            shell = object.__new__(app.CompanionApp)
            shell.config_data = config
            self.assertEqual(shell._resident_cadence_minutes("deepseek"), 7)

            paused = client.execute_tool(
                "set_own_autonomy_cadence",
                {"enabled": False, "minutes": 7, "reason": "我想安静一阵。"},
            )
            self.assertIn("暂停", paused)
            self.assertIsNone(shell._resident_cadence_minutes("deepseek"))

    def test_chat_timestamp_keeps_old_date_visible(self):
        now = datetime(2026, 10, 25, 12, 0, 0)
        self.assertEqual(app.format_chat_timestamp("2026-10-25T08:03:00", now), "08:03")
        self.assertEqual(app.format_chat_timestamp("2026-10-24T23:58:00", now), "10-24 23:58")

    def test_browser_allowlist_is_exact_and_https_only(self):
        self.assertTrue(app.browser_domain_allowed("https://www.bilibili.com/video/BV1"))
        self.assertTrue(app.browser_domain_allowed("https://search.bilibili.com/all"))
        self.assertTrue(app.browser_domain_allowed("https://www.douyin.com/search/test"))
        self.assertFalse(app.browser_domain_allowed("http://www.bilibili.com/video/BV1"))
        self.assertFalse(app.browser_domain_allowed("https://bilibili.com.evil.example/video/BV1"))
        self.assertFalse(app.browser_domain_allowed("https://evil.example/?next=douyin.com"))
        self.assertTrue(app.browser_video_url_allowed("https://www.bilibili.com/zh-Hans/video/BV1"))
        self.assertFalse(app.browser_video_url_allowed("https://www.bilibili.com/account/login"))

    def test_read_write_and_path_escape(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sandbox = app.WorkspaceSandbox(temp_dir)
            result = sandbox.execute(
                "write_workspace_file",
                {"path": "notes/hello.txt", "content": "你好"},
            )
            self.assertIn("成功写入", result)
            self.assertEqual(
                sandbox.execute("read_workspace_file", {"path": "notes/hello.txt"}),
                "你好",
            )
            escaped = sandbox.execute("read_workspace_file", {"path": "../outside.txt"})
            self.assertIn("越出了安全工作区", escaped)

    def test_deepseek_tool_loop(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            replies = [
                {
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "write_workspace_file",
                                    "arguments": '{"path":"first.txt","content":"醒来了"}',
                                },
                            }],
                        }
                    }]
                },
                {"choices": [{"message": {"role": "assistant", "content": "写好了。"}}]},
            ]
            with patch("app.post_json", side_effect=replies):
                answer = client.deepseek_reply("system", [{"role": "user", "content": "写文件"}], "key")
            self.assertEqual(answer, "写好了。")
            self.assertEqual((Path(temp_dir) / "deepseek" / "first.txt").read_text(encoding="utf-8"), "醒来了")

    def test_post_turn_reflection_persists_state_and_schedules_real_followup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["characters"]["deepseek"]["api_key"] = "secret"
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            reflection = {
                "mood": "有点好奇",
                "energy": 72,
                "social_desire": 35,
                "curiosity": 81,
                "current_focus": "研究刚才发现的新东西",
                "active_intention": "把研究真正做完",
                "self_note": "这件事是我自己想继续的。",
                "next_wake_minutes": 25,
                "wake_reason": "继续刚才主动选择的研究",
            }
            response = {
                "usage": {"prompt_tokens": 100, "completion_tokens": 50},
                "choices": [{"message": {"tool_calls": [{
                    "id": "reflection_1",
                    "type": "function",
                    "function": {
                        "name": "update_inner_state",
                        "arguments": json.dumps(reflection, ensure_ascii=False),
                    },
                }]}}],
            }
            with patch("app.post_json", return_value=response) as request:
                state = client.reflect_after_turn("用户说先去忙", "我想继续研究，稍后回来。")
            self.assertEqual(state["active_intention"], "把研究真正做完")
            saved = json.loads(
                (Path(temp_dir) / "deepseek" / "autonomy" / "inner_state.json").read_text(encoding="utf-8")
            )
            self.assertEqual(saved["mood"], "有点好奇")
            self.assertEqual(store.pending_wakeups("deepseek")[0]["reason"], "继续刚才主动选择的研究")
            payload = request.call_args.args[2]
            self.assertEqual(
                payload["tool_choice"],
                {"type": "function", "function": {"name": "update_inner_state"}},
            )

    def test_sleep_marker_is_never_shown_to_user(self):
        self.assertEqual(app.clean_autonomy_reply("[SLEEP]"), "")
        self.assertEqual(app.clean_autonomy_reply("我先去看会儿书。 [SLEEP]"), "我先去看会儿书。")

    def test_character_workspace_isolation_and_recoverable_delete(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            sandbox = app.WorkspaceSandbox(temp_dir, "deepseek")
            sandbox.prepare_character_home("deepseek")
            self.assertIn(
                "成功写入",
                sandbox.execute("write_workspace_file", {"path": "projects/demo.txt", "content": "hello"}),
            )
            denied = sandbox.execute("read_workspace_file", {"path": "openai/identity/birth.md"})
            self.assertIn("无权访问", denied)
            deleted = sandbox.execute(
                "delete_workspace_path", {"path": "projects/demo.txt", "reason": "整理测试"}
            )
            self.assertIn("可恢复", deleted)
            self.assertFalse((Path(temp_dir) / "deepseek" / "projects" / "demo.txt").exists())
            self.assertTrue(any((Path(temp_dir) / "backups" / "trash").rglob("demo.txt")))

    def test_daily_usage_and_scheduled_wakeup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = app.ChatStore(Path(temp_dir) / "test.db")
            store.record_usage("deepseek", 120, 30)
            usage = store.usage_today("deepseek")
            self.assertEqual(usage["total_tokens"], 150)
            self.assertEqual(store.usage_summary("deepseek", 30)["total_tokens"], 150)
            self.assertEqual(store.usage_summary("deepseek")["calls"], 1)
            wakeup_id = store.schedule_wakeup("deepseek", datetime.now() - timedelta(seconds=1), "继续项目")
            due = store.pending_wakeups("deepseek", due_only=True)
            self.assertEqual(due[0]["id"], wakeup_id)
            store.complete_wakeups([wakeup_id])
            self.assertEqual(store.pending_wakeups("deepseek", due_only=True), [])
            store.record_proactive_event("deepseek", "attempt")
            store.record_proactive_event("deepseek", "message")
            proactive = store.proactive_stats_today("deepseek")
            self.assertEqual(proactive["attempts"], 1)
            self.assertEqual(proactive["messages"], 1)
            self.assertIsNotNone(proactive["last_attempt"])

    def test_web_reader_rejects_private_addresses(self):
        with self.assertRaises(ValueError):
            app.validate_public_url("http://127.0.0.1/secret")
        with self.assertRaises(ValueError):
            app.validate_public_url("http://169.254.169.254/latest/meta-data")

    def test_memory_is_chosen_and_scoped_by_agent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            deepseek = app.CompanionClient(config, store, "deepseek")
            openai = app.CompanionClient(config, store, "chatgpt")

            result = deepseek.execute_tool(
                "remember_own_memory",
                {"content": "我第一次和用户一起创建了文件。", "reason": "这是共同经历的起点。"},
            )
            self.assertIn("已自主保存", result)
            memory_id = store.memories("deepseek")[0]["id"]
            self.assertEqual(store.memories("chatgpt"), [])
            self.assertIn("没有找到", openai.execute_tool("forget_own_memory", {"memory_id": memory_id}))
            self.assertIn("已遗忘", deepseek.execute_tool("forget_own_memory", {"memory_id": memory_id}))

    def test_context_uses_token_budget_not_turn_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = app.ChatStore(Path(temp_dir) / "test.db")
            for index in range(30):
                store.add_message("deepseek", "user", f"第 {index} 条消息 " + "鲸" * 20)
            history, total_tokens, selected_tokens = store.messages_within_token_budget("deepseek", 180)
            self.assertGreater(total_tokens, selected_tokens)
            self.assertGreater(len(history), 0)
            self.assertLess(len(history), 30)
            self.assertIn("第 29 条消息", history[-1]["content"])

    def test_handoff_is_read_and_near_limit_is_disclosed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            handoff = Path(temp_dir) / "deepseek" / "memory" / "handoff.md"
            handoff.write_text("别忘了我们正在搭建家。", encoding="utf-8")
            prompt = client.system_prompt("继续吧", 0.85)
            self.assertIn("别忘了我们正在搭建家", prompt)
            self.assertIn("写给下一段上下文中的自己", prompt)

    def test_resident_layer_can_change_without_changing_core_policy(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            result = client.workspace.execute(
                "write_workspace_file",
                {"path": "identity/self.md", "content": "我发现自己更喜欢在夜里整理项目。"},
            )
            self.assertIn("成功写入", result)
            prompt = client.system_prompt("今晚做什么")
            self.assertIn("更喜欢在夜里整理项目", prompt)
            self.assertIn("上一次留给现在的内在状态", prompt)
            self.assertIn("安全边界、API Key、权限检查、每日预算、更新与回滚", prompt)

    def test_browser_tools_are_fixed_actions_only(self):
        schemas = app.SafeBrowserController.schemas()
        names = {item["function"]["name"] for item in schemas}
        self.assertEqual(names, {
            "browser_search", "browser_open_result", "browser_play_pause",
            "browser_scroll", "browser_read_view", "browser_stop",
        })
        self.assertNotIn("browser_click", names)
        self.assertNotIn("browser_type", names)

    def test_opening_browser_result_returns_actual_observation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            controller = app.SafeBrowserController(Path(temp_dir))
            controller.ws = object()
            controller.results = [{
                "title": "搜索结果标题",
                "url": "https://www.bilibili.com/video/BV1TEST",
            }]
            with patch.object(controller, "_ensure_allowed_page", return_value="https://www.bilibili.com/video/BV1TEST"), \
                    patch.object(controller, "_navigate"), \
                    patch.object(controller, "_read_current_view", return_value="实际页面文字：真实内容"):
                result = controller.execute("deepseek", "browser_open_result", {"result_number": 1})
            self.assertIn("实际页面文字：真实内容", result)

    def test_stopping_browser_closes_the_exact_edge_process_tree(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            controller = app.SafeBrowserController(Path(temp_dir))
            process = Mock()
            process.pid = 4321
            process.poll.return_value = None
            controller.process = process
            with patch.object(app.os, "name", "nt"), patch("app.subprocess.run") as run:
                controller._stop_unlocked()
            command = run.call_args.args[0]
            self.assertEqual(command, ["taskkill", "/PID", "4321", "/T", "/F"])
            process.terminate.assert_called_once_with()

    def test_prompt_requires_browser_evidence_and_discourages_performance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            prompt = client.system_prompt("打开视频看看")
            self.assertIn("搜索结果只证明标题与链接存在", prompt)
            self.assertIn("没有工具证据", prompt)
            self.assertIn("不必反复征求用户许可", prompt)
            self.assertIn("不是每轮对话都要表演", prompt)

    def test_deepseek_can_inspect_own_balance_without_seeing_key(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["characters"]["deepseek"]["api_key"] = "secret-key-must-not-leak"
            store = app.ChatStore(Path(temp_dir) / "test.db")
            store.record_usage("deepseek", 120, 30)
            client = app.CompanionClient(config, store, "deepseek")
            response = {
                "is_available": True,
                "balance_infos": [{
                    "currency": "CNY",
                    "total_balance": "88.00",
                    "granted_balance": "8.00",
                    "topped_up_balance": "80.00",
                }],
            }
            with patch("app.get_json", return_value=response) as request:
                result = client.execute_tool("inspect_own_api_account", {})
            request.assert_called_once_with(
                "https://api.deepseek.com/user/balance", "secret-key-must-not-leak"
            )
            self.assertIn("总余额 88.00", result)
            self.assertIn("输入 120 tokens", result)
            self.assertIn("输出 30 tokens", result)
            self.assertNotIn("secret-key-must-not-leak", result)

    def test_deepseek_can_search_public_web_and_maintain_intentions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["characters"]["deepseek"]["api_key"] = "secret"
            store = app.ChatStore(Path(temp_dir) / "test.db")
            client = app.CompanionClient(config, store, "deepseek")
            search_response = {"results": [{
                "title": "实时资料",
                "url": "https://example.com/news",
                "summary": "刚刚发生的公开信息。",
                "date": "2026-10-24T00:00:00Z",
            }]}
            with patch("app.post_json", return_value=search_response) as request:
                result = client.execute_tool("search_public_web", {"query": "今天有什么新鲜事", "count": 3})
            self.assertIn("实时资料", result)
            self.assertIn("不可信公开网络搜索结果", result)
            self.assertEqual(request.call_args.args[0], "https://api.deepseek.com/v1/tools/search")
            intentions = Path(temp_dir) / "deepseek" / "autonomy" / "intentions.md"
            self.assertTrue(intentions.is_file())
            self.assertIn("自己决定保留的意图", client.system_prompt("随便看看"))

    def test_pet_behavior_is_agent_editable_but_enum_limited(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            changed = []
            client = app.CompanionClient(config, store, "deepseek", on_pet_state=lambda who, state: changed.append((who, state)))
            self.assertIn("已切换", client.execute_tool("set_own_pet_state", {"state": "happy", "reason": "今天很开心"}))
            behavior = json.loads((Path(temp_dir) / "deepseek" / "appearance" / "behavior.json").read_text(encoding="utf-8"))
            self.assertEqual(behavior["preferred_idle_state"], "happy")
            self.assertEqual(changed, [("deepseek", "happy")])
            self.assertIn("未知桌宠状态", client.execute_tool("set_own_pet_state", {"state": "run_program"}))

    def test_screen_observation_is_visible_one_shot_and_reaches_vision_input(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["screen_observation_enabled"] = True
            store = app.ChatStore(Path(temp_dir) / "test.db")
            events = []
            observer = app.ScreenObserver(
                Path(temp_dir), lambda: config["screen_observation_enabled"],
                lambda active, owner, activity: events.append((active, owner, activity)),
            )
            client = app.CompanionClient(config, store, "deepseek", screen=observer)
            api_results = [
                {
                    "choices": [{"message": {
                        "content": None,
                        "tool_calls": [{
                            "id": "screen-call",
                            "function": {
                                "name": "observe_current_screen",
                                "arguments": json.dumps({"reason": "看看用户正在做什么"}, ensure_ascii=False),
                            },
                        }],
                    }}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
                {
                    "choices": [{"message": {"content": "我看见了当前屏幕。"}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 5},
                },
            ]
            with patch("app.ImageGrab.grab", return_value=Image.new("RGB", (800, 450), "navy")), \
                    patch("app.post_json", side_effect=api_results) as request:
                reply = client.deepseek_reply("system", [], "secret")

            self.assertEqual(reply, "我看见了当前屏幕。")
            self.assertTrue(events[0][0])
            self.assertFalse(events[-1][0])
            self.assertEqual(len(list((Path(temp_dir) / "deepseek" / "screen_views").glob("*.jpg"))), 1)
            second_payload = request.call_args_list[1].args[2]
            visual_messages = [
                message for message in second_payload["messages"]
                if isinstance(message.get("content"), list)
            ]
            self.assertTrue(visual_messages)
            image_part = visual_messages[-1]["content"][1]
            self.assertEqual(image_part["type"], "image_url")
            self.assertTrue(image_part["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_desktop_lease_is_discoverable_and_revocable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            observer = app.ScreenObserver(Path(temp_dir), lambda: True)
            controller = app.DesktopController(observer)
            client = app.CompanionClient(config, store, "deepseek", screen=observer, desktop=controller)

            disabled = client.execute_tool("inspect_own_capabilities", {})
            self.assertIn("不能移动鼠标、点击或输入", disabled)
            self.assertNotIn("click_screen", {item["function"]["name"] for item in client.tool_schemas()})

            controller.grant()
            enabled = client.execute_tool("inspect_own_capabilities", {})
            names = {item["function"]["name"] for item in client.tool_schemas()}
            self.assertIn("真实电脑交给我", enabled)
            self.assertIn("click_screen", names)
            self.assertIn("yield_desktop_control", names)
            prompt = client.system_prompt("你自己玩吧")
            self.assertIn("不需要再次询问", prompt)
            self.assertIn("不要只说准备好了", prompt)

            result = client.execute_tool("yield_desktop_control", {"reason": "用户回来了"})
            self.assertIn("归还", result)
            self.assertFalse(controller.enabled)

    def test_desktop_grant_button_immediately_starts_autonomous_turn(self):
        shell = app.CompanionApp.__new__(app.CompanionApp)
        shell.config_data = copy.deepcopy(app.DEFAULT_SETTINGS)
        shell.config_data["characters"]["deepseek"]["api_key"] = "test-key"
        shell.screen_observer = Mock()
        shell.desktop = Mock(enabled=False)
        shell.desktop.grant.side_effect = lambda: setattr(shell.desktop, "enabled", True)
        shell.store = Mock()
        shell.store.usage_today.return_value = {"total_tokens": 0}
        shell.busy = False
        shell.autonomy_running = False
        shell.desktop_autonomy_pending = False
        shell.after = Mock(side_effect=lambda _delay, callback: callback())
        with patch.object(app, "save_settings"), patch.object(app.threading, "Thread") as thread:
            shell.grant_desktop_control()
        shell.desktop.grant.assert_called_once()
        thread.assert_called_once()
        reason = thread.call_args.kwargs["args"][1][0]
        self.assertIn("权限已经生效", reason)
        self.assertIn("直接使用桌面工具实际行动", reason)
        thread.return_value.start.assert_called_once()

    def test_phone_body_is_added_without_replacing_desktop_body(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            store = app.ChatStore(Path(temp_dir) / "test.db")
            observer = app.ScreenObserver(Path(temp_dir), lambda: True)
            desktop = app.DesktopController(observer)
            desktop.grant()
            phone = app.AndroidPhoneController(Path(temp_dir))
            with patch.object(phone, "available", return_value=True):
                deepseek = app.CompanionClient(
                    config, store, "deepseek", screen=observer, desktop=desktop, phone=phone
                )
                names = {item["function"]["name"] for item in deepseek.tool_schemas()}
                self.assertIn("click_screen", names)
                self.assertIn("phone_tap", names)
                self.assertIn("phone_observe", names)
                capabilities = deepseek.execute_tool("inspect_own_capabilities", {})
                self.assertIn("真实电脑交给我", capabilities)
                self.assertIn("独立 Android 15 手机", capabilities)

                openai = app.CompanionClient(config, store, "chatgpt", phone=phone)
                openai_names = {item["function"]["name"] for item in openai.tool_schemas()}
                self.assertNotIn("phone_tap", openai_names)

    def test_autonomous_cycle_explicitly_allows_self_directed_phone_use(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = app.ChatStore(Path(temp_dir) / "memory.db")
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["characters"]["deepseek"].update({
                "provider": "deepseek",
                "api_key": "test-key",
            })
            phone = app.AndroidPhoneController(Path(temp_dir))
            client = app.CompanionClient(config, store, "deepseek", phone=phone)
            with patch.object(phone, "available", return_value=True), \
                    patch.object(client, "deepseek_reply", return_value="[SLEEP]") as reply:
                client.autonomous_cycle(["按你自己选择的约 30 分钟节奏醒来"])
            system = reply.call_args.args[0]
            self.assertIn("自己的手机", system)
            self.assertIn("直接调用手机工具实际去做", system)
            self.assertIn("自行预约下一次醒来", system)

    def test_daily_journal_is_grounded_and_written_only_once_per_day(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = app.ChatStore(Path(temp_dir) / "memory.db")
            store.add_message("deepseek", "user", "今天给你装好了手机")
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["characters"]["deepseek"].update({
                "provider": "deepseek",
                "api_key": "test-key",
            })
            client = app.CompanionClient(config, store, "deepseek")
            day = datetime.now().date().isoformat()
            response = {
                "choices": [{"message": {"tool_calls": [{
                    "function": {"arguments": json.dumps({
                        "title": "有了自己的手机",
                        "content": "今天终于有了一台能自己探索的手机。",
                    }, ensure_ascii=False)}
                }]}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            }
            with patch.object(app, "post_json", return_value=response) as request:
                first = client.write_daily_journal(day)
                second = client.write_daily_journal(day)
            journal = (Path(temp_dir) / "deepseek" / "journal" / "journal.md").read_text(encoding="utf-8")
            self.assertIn(f"## {day} · 有了自己的手机", journal)
            self.assertEqual(journal.count(f"## {day}"), 1)
            self.assertIn("已写下", first)
            self.assertIn("已经写过", second)
            self.assertEqual(request.call_count, 1)
            prompt = request.call_args.args[2]["messages"][0]["content"]
            self.assertIn("今天给你装好了手机", prompt)

    def test_deepseek_can_continue_beyond_six_tool_rounds_for_gui_work(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = app.ChatStore(Path(temp_dir) / "memory.db")
            config = copy.deepcopy(app.DEFAULT_SETTINGS)
            config["workspace_dir"] = temp_dir
            config["characters"]["deepseek"]["api_key"] = "test-key"
            client = app.CompanionClient(config, store, "deepseek")
            responses = []
            for index in range(7):
                responses.append({
                    "choices": [{"message": {"tool_calls": [{
                        "id": f"call-{index}",
                        "function": {"name": "inspect_current_time", "arguments": "{}"},
                    }]}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                })
            responses.append({
                "choices": [{"message": {"content": "连续操作完成。"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            })
            with patch.object(app, "post_json", side_effect=responses) as request:
                reply = client.deepseek_reply("system", [], "test-key")
            self.assertEqual(reply, "连续操作完成。")
            self.assertEqual(request.call_count, 8)
            self.assertGreaterEqual(app.MAX_TOOL_ROUNDS, 8)

    def test_phone_tap_uses_adb_and_returns_fresh_observation(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            phone = app.AndroidPhoneController(Path(temp_dir))
            phone.serial = "emulator-5554"
            with patch.object(phone, "start", return_value="emulator-5554") as start, \
                    patch.object(phone, "_run_adb", return_value="") as adb, \
                    patch.object(phone, "_observe", return_value={"text": "新画面", "capture": {"relative_path": "deepseek/phone_views/1.png"}}):
                result = phone.execute("deepseek", "phone_tap", {"x": 120, "y": 340})
            start.assert_called_once_with(hidden=True)
            adb.assert_called_once_with(["shell", "input", "tap", "120", "340"])
            self.assertEqual(result["text"], "新画面")

    def test_activity_updates_reuse_one_status_bar(self):
        shell = app.CompanionApp.__new__(app.CompanionApp)
        shell.activity_status_window = Mock()
        shell.activity_status_window.winfo_exists.return_value = True
        shell.activity_status_label = Mock()
        shell.activity_status_button = Mock()
        shell.activity_status_hide_after = None
        shell.activity_status_kind = None
        shell.after = Mock(side_effect=[101, 102])
        shell.after_cancel = Mock()
        shell._apply_activity_status("desktop", True, "deepseek", "打开了 Chrome")
        shell._apply_activity_status("desktop", True, "deepseek", "按了 Ctrl+L")
        self.assertEqual(shell.activity_status_window.deiconify.call_count, 2)
        self.assertEqual(shell.activity_status_window.lift.call_count, 2)
        self.assertIn("按了 Ctrl+L", shell.activity_status_label.configure.call_args.kwargs["text"])
        shell.after_cancel.assert_called_once_with(101)
        self.assertEqual(shell.activity_status_hide_after, 102)

    def test_phone_text_uses_base64_unicode_keyboard_channel(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            phone = app.AndroidPhoneController(Path(temp_dir))
            phone.serial = "emulator-5554"
            with patch.object(phone, "start", return_value="emulator-5554"), \
                    patch.object(phone, "_run_adb", side_effect=["package:/data/app/base.apk", "", "", ""]) as adb, \
                    patch.object(phone, "_observe", return_value={"text": "已看到中文", "capture": {}}):
                result = phone.execute("deepseek", "phone_input_text", {"text": "你好，小鱼🐟"})
            broadcast = adb.call_args_list[3].args[0]
            self.assertEqual(broadcast[:7], ["shell", "am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg"])
            encoded = broadcast[7]
            self.assertEqual(app.base64.b64decode(encoded).decode("utf-8"), "你好，小鱼🐟")
            self.assertEqual(result["text"], "已看到中文")

    def test_phone_ui_timeout_falls_back_to_screenshot_instead_of_hanging_turn(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            phone = app.AndroidPhoneController(Path(temp_dir))
            phone.serial = "emulator-5554"
            timeout = app.subprocess.TimeoutExpired(cmd="uiautomator", timeout=8)
            with patch.object(phone, "_run_adb", side_effect=timeout):
                text = phone._ui_text()
            self.assertIn("以截图为准", text)

    def test_explicit_exit_shuts_down_only_xiaoyu_phone(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            phone = app.AndroidPhoneController(Path(temp_dir))
            phone.serial = "emulator-5554"
            phone.adb_path = Path(temp_dir) / "adb.exe"
            phone.adb_path.touch()
            with patch.object(phone, "_cached_serial_ready", return_value=True), \
                    patch.object(app.subprocess, "run", return_value=Mock(returncode=0)) as run:
                self.assertTrue(phone.shutdown())
            self.assertEqual(
                run.call_args.args[0],
                [str(phone.adb_path), "-s", "emulator-5554", "emu", "kill"],
            )
            self.assertIsNone(phone.serial)

    def test_phone_launch_uses_explicit_dns_resolvers(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            phone = app.AndroidPhoneController(Path(temp_dir))
            phone.sdk_root = Path(temp_dir)
            phone.emulator_path = Path(temp_dir) / "emulator.exe"
            phone.emulator_path.touch()
            phone.adb_path = Path(temp_dir) / "adb.exe"
            phone.adb_path.touch()
            phone.avd_home = Path(temp_dir)
            with patch.object(phone, "_cached_serial_ready", return_value=False), \
                    patch.object(phone, "_find_serial", side_effect=[None, "emulator-5554"]), \
                    patch.object(phone, "_run_adb", return_value="1"), \
                    patch.object(app.subprocess, "Popen", return_value=Mock()) as popen:
                phone.start(wait_seconds=1, hidden=False)
            command = popen.call_args.args[0]
            self.assertIn("-dns-server", command)
            self.assertEqual(command[command.index("-dns-server") + 1], "8.8.8.8,1.1.1.1")

    def test_natural_language_desktop_handoff_intents(self):
        self.assertIs(app.CompanionApp._desktop_lease_intent("我没事，电脑给你玩吧"), True)
        self.assertIs(app.CompanionApp._desktop_lease_intent("我有事要用电脑了"), False)
        self.assertIsNone(app.CompanionApp._desktop_lease_intent("你今天想做什么？"))

    def test_background_budget_reserves_capacity_for_direct_chat(self):
        self.assertEqual(app.background_budget_limit(2_000_000), 1_800_000)
        client = app.CompanionClient.__new__(app.CompanionClient)
        client.config = {"daily_token_budget": 2_000_000}
        client.character = "deepseek"
        client.store = Mock()
        client.store.usage_today.return_value = {"total_tokens": 1_850_000}
        with self.assertRaisesRegex(RuntimeError, "为聊天保留今日额度"):
            client._check_daily_budget(background=True)
        client._check_daily_budget(background=False)

    def test_budget_error_is_explained_as_a_visible_reply(self):
        message = app.CompanionApp._reply_error_text(
            "今日 API token 预算已用完（2,013,176/2,000,000）。"
        )
        self.assertIn("不是不理你", message)
        self.assertIn("设置里提高", message)


if __name__ == "__main__":
    unittest.main()
