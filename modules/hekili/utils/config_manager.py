import json
import os
import threading

from modules.hekili.utils.logger import log


#: 写 config.json 的锁。键盘钩子线程和 UI 线程都会写，见 `save()` 的注释。
_WRITE_LOCK = threading.Lock()


def _fill_missing(defaults: dict, loaded: dict) -> dict:
    """
    递归补默认键：`defaults` 里有、`loaded` 里没有的，用默认值填上。

    **不覆盖已有值** —— 用户调过的手感参数比默认值重要。
    嵌套 dict 递归，其它类型（数字/字符串/列表）直接取 `loaded` 的。
    """
    out = dict(loaded)
    for key, dflt in defaults.items():
        if key not in out:
            out[key] = dflt
        elif isinstance(dflt, dict) and isinstance(out[key], dict):
            out[key] = _fill_missing(dflt, out[key])
    return out


class ConfigManager:
    """
    全局配置管理器（单例）。

    config.json 用点号路径访问，例如：
        config.get("settings.current_device")
        config.update_setting("settings.current_device", "xbox")

    v1.1 优化点
    ----------
    - 写入前先比对值：值没变就不落盘。拖窗口、切设备这类高频操作
      以前每次都要把整个 JSON 序列化一遍，现在同值写入直接返回。
    - 新增 `update_settings()` 批量写入，多个键只写一次盘。
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ConfigManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        # 打包后配置放在 exe 同级；开发环境在项目根目录（统一根查找，见 utils.paths）
        from modules.hekili.utils.paths import project_root
        base_path = str(project_root())

        self.config_path = os.path.join(base_path, "config.json")
        self.data = {}

        self.load()
        self._initialized = True

    # ================================================================ 读写

    def load(self):
        """从磁盘重新载入配置。"""
        if not os.path.exists(self.config_path):
            log.info("配置文件不存在，生成默认配置")
            self.create_default()

        try:
            with open(self.config_path, 'r', encoding='utf-8') as f:
                self.data = json.load(f)
        except Exception as e:
            log.warning(f"配置文件损坏: {e}")
            self.data = self._defaults()
            return

        # 补齐新增的键（不覆盖用户改过的值）。
        #
        # 不加这一步的话，老 config.json 缺 `timing.durations_ms.swap`，
        # `config.get("timing.durations_ms.swap", "swap")` 会返回**字符串**
        # 当成毫秒数用；缺 `assets.folder_mapping.swap` 则裸切找不到图标。
        # 两种都不报错，只是表现怪。
        self.data = _fill_missing(self._defaults(), self.data)

    # -------------------------------------------------------------- 写盘

    def save(self):
        """把内存中的配置写回磁盘（整个文件覆写，调用方自行控制频率）。

        加锁是因为 `InputListener` 的键盘钩子跑在 **keyboard 自己的线程**，
        而窗口位置、透明度这些在主线程写 —— 两个线程同时 open(w) 会互相
        截断，写出来的 JSON 一半是新的、一半是旧的，下次启动直接读不出来。
        """
        with _WRITE_LOCK:
            try:
                # 自己建目录，**不依赖 logger 先跑过**：日志目录是 logger 建的，
                # 而 config 可能比 logger 先落盘（比如只改设置没打日志的场景）。
                # import 顺序一换，写配置就会静默失败 —— `except` 只记日志。
                _dir = os.path.dirname(self.config_path)
                if _dir:
                    os.makedirs(_dir, exist_ok=True)
                with open(self.config_path, 'w', encoding='utf-8') as f:
                    json.dump(self.data, f, indent=2, ensure_ascii=False)
            except Exception as e:
                log.error(f"保存配置失败: {e}")

    # ================================================================ 访问

    def get(self, key, default=None):
        """按点号路径读取，不存在时返回 default。"""
        keys = key.split('.')
        value = self.data
        try:
            for k in keys:
                value = value[k]
            return value
        except (KeyError, TypeError):
            return default

    def _apply(self, key, value):
        """
        在内存里写入一个值。

        :return: True 表示值确实发生了变化（需要落盘），False 表示没变
        """
        keys = key.split('.')
        d = self.data
        for k in keys[:-1]:
            d = d.setdefault(k, {})

        if d.get(keys[-1]) == value:
            return False
        d[keys[-1]] = value
        return True

    def update_setting(self, key, value, save=True):
        """
        写入单个配置项。

        :param save: 是否需要立即落盘。批量场景下传 False，最后调用 save()
        :return: 值是否发生变化
        """
        changed = self._apply(key, value)
        if changed and save:
            self.save()
        return changed

    def update_settings(self, mapping):
        """
        批量写入多个配置项，只落盘一次。

        :param mapping: {"settings.window_x": 100, "settings.window_y": 200}
        """
        # 注意用列表推导先把所有项都应用完，any() 短路会漏掉后面的键
        changed = any([self._apply(k, v) for k, v in mapping.items()])
        if changed:
            self.save()

    # ================================================================ 默认值

    def create_default(self):
        """生成默认 config.json（文件损坏或首次运行时使用）。"""
        self.data = self._defaults()
        self.save()

    def _defaults(self) -> dict:
        """默认配置的纯数据，不落盘 —— `create_default()` 和 `load()` 的补全都用它。"""
        default_config = {
            "settings": {
                "current_device": "xbox",
                "theme": "dark",
                "window_opacity": 0.9,
                "heavy_hold_time": 0.5,
                "strict_tap_check": True,
                "window_x": 100,
                "window_y": 100
            },
            # ---- 时间轴 / 输入缓冲（v1.2）----
            # enabled          : 总开关。关掉退化成"按一下就推进一格"的老行为
            # input_buffer_ms  : 预输入寿命。玩家提前按键，超过这个时间还没轮到，
            #                    就认为"按太早、游戏已丢弃"，不推进
            # enable_parallel  : 允许"当前动作还没结束时提前按后面的步"（如蓄力中放声骸）
            # auto_parallel    : 全局允许并行的动作组合，默认空。
            #                    鸣潮里"蓄力中放声骸"是角色特性，靠剧本写 "parallel": true 声明；
            #                    只有确认某组合全局通用时才往这里加，如 [["heavy","echo"]]
            # durations_ms     : 每类动作的占位时长。这不是游戏数据，是手感参数：
            #                    提示总是慢半拍 -> 调小；总是抢在前面 -> 调大
            # character_durations : 角色级覆盖，只写差异。例如
            #                    {"Lynae": {"heavy": 780}, "Mornye": {"skill": 470}}
            #                    层级：剧本单步 duration_ms > 这里 > durations_ms
            "timing": {
                "enabled": True,
                "input_buffer_ms": 250,
                "enable_parallel": True,
                "auto_parallel": [],
                "durations_ms": {
                    "basic": 290,
                    "heavy": 700,
                    "skill": 520,
                    "ult": 1100,
                    "echo": 520,
                    "execution": 600,
                    "dodge": 320,
                    "jump": 280,
                    "intro": 500,
                    # 裸切和协奏切人是同一个动画，时长一样
                    "swap": 500
                },
                "character_durations": {}
            },
            "controller": {
                "buttons": {
                    "a": 0,
                    "b": 1,
                    "x": 2,
                    "y": 3,
                    "lb": 4,
                    "rb": 5,
                    "view": 6,
                    "menu": 7,
                    "ls": 8,
                    "rs": 9
                },
                "axes": {
                    "lt": 4,
                    "rt": 5
                },
                "hat_": {
                    "dpad_up": "0,1",
                    "dpad_down": "0,-1",
                    "dpad_left": "-1,0",
                    "dpad_right": "1,0"
                }
            },
            "assets": {
                "folder_mapping": {
                    "basic": "normal_attack",
                    "heavy": "heavy",
                    "skill": "resonance_skill",
                    "ult": "resonance_liberation",
                    "execution": "resonance_skill",
                    "jump": "jump",
                    "dodge": "dodge",
                    "echo": "echo",
                    "intro": "character",
                    "swap": "character"
                },
                "default_filename": {
                    "basic": "normal",
                    "heavy": "heavy",
                    # skill / execution 都落在 resonance_skill 目录，文件名是 skill*.png。
                    # 以前这里写 "normal"，导致关键字永远匹配不上，只能退到
                    # 「取目录里第一张」——图片碰巧是对的，但属于运气而不是规则。
                    "skill": "skill",
                    "ult": "liberation",
                    "jump": "jump",
                    "dodge": "dodge",
                    "execution": "skill",
                    "intro": "avatar",
                    "swap": "avatar",
                    "echo": "echo"
                }
            },
            "keymaps": {
                "xbox": {
                    "start_trigger": "xbox_lb",
                    "rollback": "xbox_button_view",
                    "basic": "xbox_button_b",
                    "skill": "xbox_button_y",
                    "ult": "xbox_rb",
                    "jump": "xbox_button_a",
                    "dodge": "xbox_rt",
                    "echo": "xbox_lt",
                    "execution": "xbox_button_x",
                    "lock": "xbox_rs",
                    "intro_1": "xbox_dpad_up",
                    "intro_2": "xbox_dpad_right",
                    "intro_3": "xbox_dpad_down"
                },
                "keyboard": {
                    "start_trigger": "keyboard_x",
                    "rollback": "keyboard_v",
                    "basic": "mouse_left",
                    "skill": "keyboard_e",
                    "ult": "keyboard_r",
                    "jump": "keyboard_space",
                    "dodge": "mouse_right",
                    "echo": "keyboard_q",
                    "execution": "keyboard_f",
                    "lock": "mouse_scroll",
                    "intro_1": "keyboard_1",
                    "intro_2": "keyboard_2",
                    "intro_3": "keyboard_3"
                }
            }
        }

        return default_config


# 全局导出：其它模块直接 `from utils.config_manager import config`
config = ConfigManager()
