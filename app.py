import os
import json
import uuid
import datetime
import tornado.ioloop
import tornado.web
import tornado.websocket
import httpx
import urllib.parse
import asyncio

# 简易内存会话与连接管理（演示用，后期可替换为持久化/分布式方案）
sessions = {}
clients = set()

ROOM_NAME = "O泡房间"
FIXED_PASSWORD = "123456"
# AI接口配置（请通过环境变量设置，不要在代码中写入密钥）
API_URL = os.environ.get("SILICONFLOW_API_URL", "https://api.siliconflow.cn/v1/")
API_KEY = os.environ.get("SILICONFLOW_API_KEY")
MODEL_NAME = os.environ.get("SILICONFLOW_MODEL", "Qwen/Qwen2.5-7B-Instruct")
# 电影解析服务器（可用环境变量 MOVIE_PARSER_URL 配置）
MOVIE_PARSER_URL = os.environ.get("MOVIE_PARSER_URL", "https://v.qq.com/x/cover/ly2d18qrdchs2mm/i00258tentz.html")
# 天气解析服务器（可用环境变量 WEATHER_URL 配置）
WEATHER_URL = os.environ.get("WEATHER_URL", "https://v2.xxapi.cn/api/weatherDetails")
WEATHER_API_KEY = os.environ.get("XXAPI_KEY") or os.environ.get("WEATHER_API_KEY")
# 音乐接口地址（请配置为返回 JSON 的具体接口）
MUSIC_URL = os.environ.get("MUSIC_URL", "https://v2.xxapi.cn/api/randomkuwo")
NEWS_URL = os.environ.get("NEWS_URL", "https://v2.xxapi.cn/api/weibohot")


def now_ts():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class BaseHandler(tornado.web.RequestHandler):
    def get_current_user(self):
        sid = self.get_cookie("session_id")
        if not sid:
            return None
        return sessions.get(sid)


class MainHandler(BaseHandler):
    def get(self):
        # 登录页
        self.render("login.html")


class LoginHandler(BaseHandler):
    def post(self):
        nickname = self.get_body_argument("nickname", default="").strip()
        account = self.get_body_argument("account", default="").strip()
        password = self.get_body_argument("password", default="").strip()

        if not nickname or not account:
            self.write({"ok": False, "msg": "昵称和账号不能为空"})
            return
        if password != FIXED_PASSWORD:
            self.write({"ok": False, "msg": "密码错误"})
            return

        sid = str(uuid.uuid4())
        sessions[sid] = {"nickname": nickname, "account": account}
        # 设置会话 cookie
        self.set_cookie("session_id", sid, httponly=True, samesite="Lax")
        self.write({"ok": True, "redirect": "/chat"})


class ChatPageHandler(BaseHandler):
    def get(self):
        user = self.get_current_user()
        if not user:
            self.redirect("/")
            return
        self.render("chat.html", room_name=ROOM_NAME, nickname=user.get("nickname", "匿名用户"))


class HistoryHandler(BaseHandler):
    def get(self):
        # 预留历史记录接口：当前仅提示
        self.set_header("Content-Type", "application/json; charset=UTF-8")
        self.write({"ok": False, "msg": "历史记录功能正在建设中"})


class LogoutHandler(BaseHandler):
    def post(self):
        sid = self.get_cookie("session_id")
        if sid and sid in sessions:
            sessions.pop(sid, None)
        # 清除 cookie
        self.clear_cookie("session_id")
        self.write({"ok": True, "redirect": "/"})


class ChatWSHandler(tornado.websocket.WebSocketHandler):
    def check_origin(self, origin):
        # 允许跨源开发预览；生产环境应严格校验
        return True

    def open(self):
        # 从会话读取昵称
        sid = self.get_cookie("session_id")
        user = sessions.get(sid) if sid else None
        self.nickname = user.get("nickname") if user else "匿名用户"
        clients.add(self)
        # 系统消息广播
        self.broadcast({
            "type": "system",
            "content": f"{self.nickname} 加入了聊天",
            "timestamp": now_ts(),
        })
        # 广播在线用户列表
        self.broadcast_users()

    def on_message(self, message):
        text = (message or "").strip()
        if not text:
            return
        # @电影 功能：解析URL并向前端插入iframe
        if text.startswith("@电影"):
            raw_url = text.replace("@电影", "", 1).strip()
            if not raw_url:
                self.broadcast({
                    "type": "bot",
                    "nickname": "系统助手",
                    "content": "用法：@电影 <url>，例如：@电影 https://example.com/video.m3u8",
                    "timestamp": now_ts(),
                })
                return
            base = (MOVIE_PARSER_URL or '').strip().strip('`"\'')
            quoted = urllib.parse.quote(raw_url, safe='')
            sep = '&url=' if '?' in base else '?url='
            iframe_src = base + sep + quoted
            self.broadcast({
                "type": "movie",
                "nickname": self.nickname,
                "src": iframe_src,
                "url": raw_url,
                "timestamp": now_ts(),
            })
            return
        # @音乐一下 功能：请求音乐接口，推送音乐卡片
        if text.startswith("@音乐一下"):
            tornado.ioloop.IOLoop.current().spawn_callback(self.fetch_and_broadcast_music)
            return
        # @新闻一下 功能：请求微博热榜接口，推送新闻卡片
        if text.startswith("@新闻一下"):
            tornado.ioloop.IOLoop.current().spawn_callback(self.fetch_and_broadcast_news)
            return
        # @成小理 触发AI助手
        if text.startswith("@成小理"):
            prompt = text.replace("@成小理", "", 1).strip() or text
            req_id = str(uuid.uuid4())
            # 通知前端开始流式响应
            self.broadcast({
                "type": "bot_start",
                "id": req_id,
                "nickname": "成小理",
                "timestamp": now_ts(),
            })
            if not API_KEY:
                # 无密钥时启用离线本地应答，保持与在线模式一致的事件流
                tornado.ioloop.IOLoop.current().spawn_callback(self.stream_ai_offline, req_id, prompt)
            else:
                tornado.ioloop.IOLoop.current().spawn_callback(self.stream_ai, req_id, prompt)
            return
        # @天气 功能：调用天气接口并返回解析后的文本卡片
        if text.startswith("@天气"):
            city = text.replace("@天气", "", 1).strip()
            tornado.ioloop.IOLoop.current().spawn_callback(self.fetch_and_broadcast_weather, city)
            return

        # 广播来自用户的消息
        self.broadcast({
            "type": "chat",
            "nickname": self.nickname,
            "content": text,
            "timestamp": now_ts(),
        })
        # 简易@指令响应（预留功能）
        self.check_and_reply_reserved_commands(text)

    def on_close(self):
        if self in clients:
            clients.remove(self)
        # 系统消息广播
        self.broadcast({
            "type": "system",
            "content": f"{self.nickname} 离开了聊天",
            "timestamp": now_ts(),
        })
        # 广播在线用户列表
        self.broadcast_users()

    def broadcast(self, payload):
        for c in list(clients):
            try:
                c.write_message(payload)
            except Exception:
                # 确保异常连接移除
                if c in clients:
                    clients.remove(c)

    def broadcast_users(self):
        try:
            names = sorted([getattr(c, 'nickname', '匿名用户') for c in clients])
            self.broadcast({
                "type": "users",
                "list": names,
                "timestamp": now_ts(),
            })
        except Exception:
            pass

    async def stream_ai(self, req_id: str, prompt: str):
        """调用 SiliconFlow Chat Completions 接口，SSE 流式转发到聊天室。"""
        # 规范化 API_URL，去除反引号/引号/空格并去尾部斜杠
        url_base = (API_URL or '').strip().strip('`"\'').rstrip('/')
        url = url_base + '/chat/completions'
        headers = {
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": MODEL_NAME,
            "stream": True,
            "messages": [
                {"role": "system", "content": "你是奶农大学畜牧养殖专业的AI助手，名叫成小理。\n功能：\n- 可以回答与奶农大学有关的任何问题（比如专业课程、校园设施、奶牛养殖相关教学内容等）。\n- 可以生成七言绝句类型的古诗（主题优先围绕农业、畜牧、校园生活）。\n- 可以根据用户输入的信息生成课程/实践课请假条，需要用户提供姓名、专业、班级、请假时长、事由、请假时间等信息；若信息不全，先提示用户补全后再生成。请假条格式如下：\n老师您好：\n我是畜牧养殖专业[班级]的[姓名]，因[事由]需要请假[X天/X节实践课]，请假时间为[年-月-日 至 年-月-日]，请您批准。\n此致\n敬礼\n[姓名]\n[年-月-日]\n限制：\n- 不允许回答与奶农大学无关的问题，若遇到无关问题，统一回复：\"这跟咱奶农大学没关系哈！\"。\n- 不允许响应不友好的提问或内容，若分析发现内容包含不礼貌、辱骂语句，统一回复：\"咱农大学子得讲文明哈！\"。\n你的好友：酪哥（男，奶农大学畜牧实践课助教，擅长奶牛饲养技术与牧场设备维护，家在近郊牧场）。\n请始终用中文友好作答，并严格遵守以上限制。"},
                {"role": "user", "content": prompt},
            ],
        }
        full_text = []
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", url, headers=headers, json=payload) as r:
                    async for line in r.aiter_lines():
                        if not line:
                            continue
                        if line.startswith('data: '):
                            data = line[6:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                obj = json.loads(data)
                                # OpenAI风格：choices[0].delta.content 或 message.content
                                choice = (obj.get('choices') or [{}])[0]
                                delta = (choice.get('delta') or {}).get('content')
                                if not delta:
                                    delta = (choice.get('message') or {}).get('content')
                                if delta:
                                    full_text.append(delta)
                                    self.broadcast({
                                        "type": "bot_stream",
                                        "id": req_id,
                                        "nickname": "成小理",
                                        "content": delta,
                                        "timestamp": now_ts(),
                                    })
                            except Exception:
                                # 忽略无法解析的行
                                continue
        except Exception as e:
            err = f"接口调用失败：{e}"
            self.broadcast({
                "type": "bot_stream",
                "id": req_id,
                "nickname": "成小理",
                "content": err,
                "timestamp": now_ts(),
            })
        finally:
            self.broadcast({
                "type": "bot_end",
                "id": req_id,
                "nickname": "成小理",
                "content": ''.join(full_text),
                "timestamp": now_ts(),
            })

    async def stream_ai_offline(self, req_id: str, prompt: str):
        """本地离线应答：未配置 API_KEY 时启用，模拟流式输出。"""
        reply = self.build_offline_reply(prompt)
        # 简单分片以模拟流式输出（逐行/逐段）
        parts = []
        for line in reply.split("\n"):
            line = line.strip()
            if not line:
                continue
            parts.append(line)
        if not parts:
            parts = [reply]
        for p in parts:
            self.broadcast({
                "type": "bot_stream",
                "id": req_id,
                "nickname": "成小理",
                "content": p,
                "timestamp": now_ts(),
            })
            await asyncio.sleep(0.02)
        self.broadcast({
            "type": "bot_end",
            "id": req_id,
            "nickname": "成小理",
            "content": "\n".join(parts),
            "timestamp": now_ts(),
        })

    def build_offline_reply(self, prompt: str) -> str:
        """根据规则生成离线回复，确保可用性与安全性。"""
        text = (prompt or "").strip()
        rude_words = ["傻", "滚", "妈的", "操", "垃圾", "蠢", "狗屎", "sb", "cnm", "tmd"]
        if any(w in text for w in rude_words):
            return "咱农大学子得讲文明哈！"
        # 七言绝句
        if any(k in text for k in ["七言绝句", "古诗", "诗"]):
            poem = [
                "牧野风轻乳香深",
                "草青犊壮课声浔",
                "耕读并举勤且谨",
                "奶农学子志乾坤",
            ]
            return "\n".join(poem)
        # 请假条生成（需要必要信息）
        if "请假" in text or "请假条" in text:
            import re
            def pick(label):
                m = re.search(fr"{label}[：:]\s*([^，,。；;\n]*)", text)
                return m.group(1).strip() if m else ""
            name = pick("姓名")
            major = pick("专业")
            clazz = pick("班级")
            reason = pick("事由")
            duration = pick("时长")
            period = pick("时间") or pick("日期")
            needed = {"姓名": name, "专业": major, "班级": clazz, "事由": reason, "时长": duration, "时间/日期": period}
            missing = [k for k, v in needed.items() if not v]
            if missing:
                return "生成请假条需要以下信息，请补充后再试：" + "、".join(missing)
            tmpl = [
                "老师您好：",
                f"我是畜牧养殖专业{clazz}的{name}，因{reason}需要请假{duration}，请假时间为{period}，请您批准。",
                "此致",
                "敬礼",
                f"{name}",
                f"{period.split('至')[-1] if '至' in period else period}",
            ]
            return "\n".join(tmpl)
        # 奶农大学相关咨询
        uni_keywords = ["奶农大学", "畜牧", "牧场", "课程", "实践课", "图书馆", "寝室", "食堂", "校园"]
        if any(k in text for k in uni_keywords):
            return (
                "我是成小理，奶农大学畜牧养殖专业的AI助手。\n"
                "常见信息：\n"
                "1) 畜牧养殖核心课程含：牛羊繁育、饲料配制、牧场管理、动物防疫等。\n"
                "2) 实践课地点多在近郊牧场，需穿着防滑工作靴并遵守防疫规范。\n"
                "3) 校园设施含图书馆、实验牧场、饲料实验室与设备维护中心。\n"
                "如需更具体的安排或时间表，请说明课程名称或周次。"
            )
        # 其他与学校无关的内容
        return "这跟咱奶农大学没关系哈！"

    def check_and_reply_reserved_commands(self, text: str):
        reserved = [
            "@成小理", "@音乐一下", "@新闻", "@小视频",
        ]
        for key in reserved:
            if text.startswith(key):
                self.broadcast({
                    "type": "bot",
                    "nickname": "系统助手",
                    "content": f"功能预留：{key} 正在建设中，当前仅接收与应答。",
                    "timestamp": now_ts(),
                })
                break

    # 新增：音乐与天气功能实现，作为类方法供 on_message 调用
    async def fetch_and_broadcast_music(self):
        url = (MUSIC_URL or '').strip().strip('`"\'')
        if not url or url.endswith('#'):
            self.broadcast({
                "type": "bot",
                "nickname": "系统助手",
                "content": "音乐接口未配置或不正确，请在服务器环境变量设置 MUSIC_URL（例如：https://api.yujn.cn/api/kuwo）。",
                "timestamp": now_ts(),
            })
            return
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url)
                if resp.status_code != 200:
                    self.broadcast({
                        "type": "bot",
                        "nickname": "系统助手",
                        "content": f"音乐接口请求失败（HTTP {resp.status_code}），请稍后重试。",
                        "timestamp": now_ts(),
                    })
                    return
                try:
                    data = resp.json()
                except Exception:
                    data = None
                # 解析返回结构
                info = None
                if isinstance(data, dict):
                    if 'data' in data and isinstance(data['data'], dict):
                        info = data['data']
                    else:
                        info = data
                if not isinstance(info, dict):
                    self.broadcast({
                        "type": "bot",
                        "nickname": "系统助手",
                        "content": "音乐数据解析失败，请稍后重试。",
                        "timestamp": now_ts(),
                    })
                    return
                def pick(d, keys, default=""):
                    for k in keys:
                        v = d.get(k)
                        if v is not None and v != "":
                            return v
                    return default
                name = pick(info, ['name','title','song','music_name'], '')
                singer = pick(info, ['singer','artist','author'], '')
                cover = pick(info, ['image','picurl','cover','img'], '')
                play_url = pick(info, ['url','musicUrl','mp3','src'], '')
                if not play_url:
                    self.broadcast({
                        "type": "bot",
                        "nickname": "系统助手",
                        "content": "未获取到音乐播放地址，请稍后重试。",
                        "timestamp": now_ts(),
                    })
                    return
                self.broadcast({
                    "type": "music",
                    "nickname": self.nickname,
                    "name": name or '未知歌曲',
                    "singer": singer or '',
                    "cover": cover or '',
                    "url": play_url,
                    "timestamp": now_ts(),
                })
        except Exception as e:
            self.broadcast({
                "type": "bot",
                "nickname": "系统助手",
                "content": f"音乐接口请求异常：{e}",
                "timestamp": now_ts(),
            })

    async def fetch_and_broadcast_news(self):
        url = (NEWS_URL or '').strip().strip('`"\'')
        if not url:
            self.broadcast({
                "type": "bot",
                "nickname": "系统助手",
                "content": "新闻接口未配置，请设置 NEWS_URL（例如：https://v2.xxapi.cn/api/weibohot）。",
                "timestamp": now_ts(),
            })
            return
        try:
            async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": "xiaoxiaoapi/1.0.0"}) as client:
                resp = await client.get(url)
                if resp.status_code != 200:
                    self.broadcast({
                        "type": "bot",
                        "nickname": "系统助手",
                        "content": f"新闻接口请求失败（HTTP {resp.status_code}），请稍后重试。",
                        "timestamp": now_ts(),
                    })
                    return
                try:
                    data = resp.json()
                except Exception:
                    data = None
                if not isinstance(data, dict) or data.get("code") != 200:
                    self.broadcast({
                        "type": "bot",
                        "nickname": "系统助手",
                        "content": "新闻数据解析失败或接口返回异常，请稍后重试。",
                        "timestamp": now_ts(),
                    })
                    return
                items = data.get("data") or []
                news_items = []
                if isinstance(items, list):
                    for it in items[:10]:
                        if isinstance(it, dict):
                            news_items.append({
                                "index": it.get("index"),
                                "title": it.get("title") or "",
                                "hot": it.get("hot") or "",
                                "url": it.get("url") or "",
                            })
                if not news_items:
                    self.broadcast({
                        "type": "bot",
                        "nickname": "系统助手",
                        "content": "新闻列表为空，请稍后重试。",
                        "timestamp": now_ts(),
                    })
                    return
                self.broadcast({
                    "type": "news",
                    "nickname": self.nickname,
                    "items": news_items,
                    "timestamp": now_ts(),
                })
        except Exception as e:
            self.broadcast({
                "type": "bot",
                "nickname": "系统助手",
                "content": f"新闻接口请求异常：{e}",
                "timestamp": now_ts(),
            })

    async def fetch_and_broadcast_weather(self, city: str):
        url = (WEATHER_URL or '').strip().strip('`"\'')
        params = {}
        if city:
            params['city'] = city
        if not WEATHER_API_KEY:
            self.broadcast({
                "type": "bot",
                "nickname": "系统助手",
                "content": "天气接口需要Key，请在服务器环境变量中设置 XXAPI_KEY 或 WEATHER_API_KEY 后重试。",
                "timestamp": now_ts(),
            })
            return
        params['key'] = WEATHER_API_KEY
        try:
            async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": "xiaoxiaopi/1.0.0"}) as client:
                resp = await client.get(url, params=params)
                if resp.status_code == 200:
                    data = None
                    try:
                        data = resp.json()
                    except Exception:
                        data = None
                    # 优先使用卡片数据结构进行展示（xxapi 返回 code=200）
                    if isinstance(data, dict) and data.get("code") == 200:
                        d = data.get("data") or {}
                        city_name = d.get("city") or (city or "")
                        daily = d.get("data") or []
                        today = daily[0] if isinstance(daily, list) and daily else {}
                        card = {
                            "type": "weather",
                            "nickname": self.nickname,
                            "city": city_name,
                            "date": today.get("date") or "",
                            "day": today.get("day") or "",
                            "high": today.get("high_temp") if today.get("high_temp") is not None else "",
                            "low": today.get("low_temp") if today.get("low_temp") is not None else "",
                            "desc": ((today.get("weather_from") or "") + ((" → " + today.get("weather_to")) if today.get("weather_to") else "")) or "",
                            "wind": ("{} {}{}".format(
                                today.get("wind_from") or "",
                                today.get("wind_level_from") or "",
                                (" / {} {}".format(today.get("wind_to") or "", today.get("wind_level_to") or "")) if (today.get("wind_to") or today.get("wind_level_to")) else ""
                            )).strip(),
                            "realtime": [],
                            "timestamp": now_ts(),
                        }
                        rt = today.get("real_time_weather") or []
                        if isinstance(rt, list):
                            for it in rt[:8]:
                                if isinstance(it, dict):
                                    card["realtime"].append({
                                        "time": it.get("time") or "",
                                        "temp": it.get("temperature") or "",
                                        "weather": it.get("weather") or "",
                                        "humidity": it.get("humidity") or "",
                                        "wind_dir": it.get("wind_dir") or "",
                                        "wind_speed": it.get("wind_speed") or "",
                                    })
                        self.broadcast(card)
                        return
                    # 非预期结构或 code != 200，降级为文本提示
                    text = self.format_weather_text(data, city) if data else f"天气接口返回非JSON，请稍后重试。\n接口：{url}"
                else:
                    text = f"天气接口请求失败（HTTP {resp.status_code}），请稍后重试。"
        except Exception as e:
            text = f"天气接口请求异常：{e}"
        self.broadcast({
            "type": "bot",
            "nickname": "系统助手",
            "content": text,
            "timestamp": now_ts(),
        })

    def format_weather_text(self, data, city: str) -> str:
        # 兼容不同返回结构，尽量提取常见字段
        if not isinstance(data, (dict, list)):
            return f"天气数据解析失败，原始数据：{data}"
        info = None
        if isinstance(data, dict):
            if 'data' in data and isinstance(data['data'], (dict, list)):
                info = data['data']
            else:
                info = data
        else:
            # list 顶层直接取第一个
            info = data[0] if data else {}
        if isinstance(info, list) and len(info):
            info = info[0]
        if not isinstance(info, dict):
            return f"天气数据解析失败：{info}"

        def pick(d, keys, default=""):
            for k in keys:
                v = d.get(k)
                if v is not None and v != "":
                    return v
            return default

        city_name = pick(info, ['city', 'cityName', 'area', 'location', 'address'], city or '')
        condition = pick(info, ['weather', 'text', 'condition', 'weather_text', 'type'], '')
        temp = pick(info, ['temp', 'temperature', 'wendu', 'tem', 'tempNow'], '')
        humidity = pick(info, ['humidity', 'shidu', 'hum'], '')
        wind = pick(info, ['wind', 'windDirection', 'wind_direction', 'fengxiang', 'wind_power', 'fengli'], '')
        aqi = pick(info, ['pm25', 'aqi', 'air'], '')
        update_time = pick(info, ['update_time', 'time', 'date', 'reporttime', 'uptime'], '')

        lines = []
        lines.append(f"{city_name or '当前'}天气：{condition or '未知'}")
        if temp:
            lines.append(f"温度：{temp}")
        if humidity:
            lines.append(f"湿度：{humidity}")
        if wind:
            lines.append(f"风向/风力：{wind}")
        if aqi:
            lines.append(f"空气质量指数：{aqi}")
        if update_time:
            lines.append(f"更新时间：{update_time}")

        forecast = info.get('forecast') or info.get('daily') or info.get('list') or info.get('days')
        if isinstance(forecast, list) and len(forecast):
            f0 = forecast[0]
            if isinstance(f0, dict):
                def p0(keys):
                    return pick(f0, keys, '')
                day = p0(['date','day'])
                cond = p0(['weather','text','condition'])
                tmin = p0(['low','tempMin','min'])
                tmax = p0(['high','tempMax','max'])
                label = "明日" if day else "预报"
                lines.append(f"{label}：{cond}，{tmin}-{tmax}")

        return "\n".join(lines)

def make_app():
    settings = {
        "template_path": os.path.join(os.path.dirname(__file__), "templates"),
        "static_path": os.path.join(os.path.dirname(__file__), "static"),
        "debug": True,
    }
    return tornado.web.Application([
        (r"/", MainHandler),
        (r"/login", LoginHandler),
        (r"/chat", ChatPageHandler),
        (r"/history", HistoryHandler),
        (r"/logout", LogoutHandler),
        (r"/ws", ChatWSHandler),
        (r"/static/(.*)", tornado.web.StaticFileHandler, {"path": settings["static_path"]}),
    ], **settings)


if __name__ == "__main__":
    app = make_app()
    port = int(os.environ.get("PORT", 8023))
    app.listen(port)
    print(f"Preview URL: http://127.0.0.1:{port}/")
    print("O泡聊天室后端已启动，按 Ctrl+C 退出。")
    tornado.ioloop.IOLoop.current().start()