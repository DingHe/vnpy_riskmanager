"""交易风控引擎。"""
import importlib
import traceback
from collections.abc import Callable
from typing import Any, cast
from pathlib import Path
from glob import glob
from types import FunctionType, MethodType, ModuleType

try:
    import winsound
except ImportError:
    # import 和 except 分支共用 winsound 这个名字，mypy 把后面的注解看成重复定义。
    winsound: ModuleType | None = None  # type: ignore[no-redef]

from vnpy.event import Event, EventEngine
from vnpy.trader.event import (
    EVENT_TICK,
    EVENT_ORDER,
    EVENT_TRADE,
    EVENT_TIMER,
    EVENT_LOG
)
from vnpy.trader.object import (
    OrderRequest,
    TickData,
    OrderData,
    TradeData,
    ContractData,
    LogData
)
from vnpy.trader.engine import BaseEngine, MainEngine
from vnpy.trader.utility import load_json, save_json
from vnpy.trader.logger import ERROR

from .template import RuleTemplate
from .base import APP_NAME, EVENT_RISK_RULE, EVENT_RISK_NOTIFY

# RiskEngine 是 VeighNa（vn.py）交易风控模块（vnpy_riskmanager）的核心业务引擎
# 负责整个风控系统的生命周期管理与实时拦截，核心职责可以概括为以下 5 点：
# 动态插件化加载规则：启动时自动扫描内置目录（vnpy_riskmanager/rules）和用户当前工作目录（./rules），动态发现并加载所有以 Rule 结尾的风控规则类。
# 拦截主引擎发单接口（Monkey Patch）：通过动态替换 MainEngine.send_order 方法，在任何策略或手动界面发起委托前，强制进行风控规则校验。只有所有启用的规则都放行，委托才会被真正发往交易接口（Gateway）。
# 按需订阅与分发事件：利用反射检查每条规则重写了哪些回调方法（on_tick / on_order / on_trade / on_timer），按需向 EventEngine 注册事件监听并精确分发，避免无效的性能开销。
# 配置持久化与热更新：从 risk_manager_setting.json 读取规则参数，支持在运行时动态更新规则参数并实时写回 JSON 文件。
# 告警与前端通信：当委托被拦截时，输出错误日志、推送风险通知事件（EVENT_RISK_NOTIFY），并在 Windows 系统下播放提示音；同时将规则运行状态推送给前端 UI（EVENT_RISK_RULE）。
class RiskEngine(BaseEngine):
    """风控引擎"""
    # 指定风控规则参数配置文件的文件名
    setting_filename: str = "risk_manager_setting.json"

    def __init__(self, main_engine: MainEngine, event_engine: EventEngine) -> None:
        """构造函数"""
        super().__init__(main_engine, event_engine, APP_NAME)

        # 规则类收集字典：key为规则名称，value为(规则类, 模块名)
        # 规则类收集字典
        # key 为规则类的名称（字符串），value 为一个元组 (规则类本身, 所在模块名)。用于在遍历文件夹加载模块时去重和暂存类定义（若用户本地目录有同名规则类，可覆盖内置规则类）。
        self.rule_classes: dict[str, tuple[type[RuleTemplate], str]] = {}

        # 风控规则实例（遍历执行检查）
        # 风控规则实例字典。key 为规则的显示名称（rule.name），value 为实例化后的 RuleTemplate 子类对象。发单检查、参数更新、数据查询时都会遍历或索引此字典。
        self.rules: dict[str, RuleTemplate] = {}

        # 风控规则配置（从文件加载）
        # 从 risk_manager_setting.json 加载的完整风控配置字典，结构通常为 {规则名称: {参数名: 参数值}}。
        self.setting: dict = load_json(self.setting_filename)

        # 风控规则字段名称映射（用于UI显示）
        # 风控规则字段英文名到中文显示名的映射字典（汇总了所有规则的 parameters 和 variables），专供前端 UI 界面在渲染表格或弹窗时将字段 key 转换为可读名称。
        self.field_name_map: dict = {}

        # 缓存：记录哪些规则需要哪些回调
        # 缓存列表，存放所有重写了 on_tick 方法的规则实例，收到行情事件时只需遍历此列表。
        self.tick_rules: list[RuleTemplate] = []
        # 缓存列表，存放所有重写了 on_order 方法的规则实例，收到委托回报时只需遍历此列表。
        self.order_rules: list[RuleTemplate] = []
        # 缓存列表，存放所有重写了 on_trade 方法的规则实例，收到成交回报时只需遍历此列表。
        self.trade_rules: list[RuleTemplate] = []
        # 缓存列表，存放所有重写了 on_timer 方法的规则实例，收到定时事件时只需遍历此列表。
        self.timer_rules: list[RuleTemplate] = []
        # 加载规则
        self.load_rules()
        # 注册事件
        self.register_events()
        # 劫持发单函数
        self.patch_functions()
    # 规则加载入口
    def load_rules(self) -> None:
        """加载本地工具"""
        # 收集所有规则类
        # 内置规则目录（vnpy_riskmanager/rules）
        path_1: Path = Path(__file__).parent.joinpath("rules")
        self.load_rules_from_folder(path_1, "vnpy_riskmanager.rules")
        # 用户当前运行目录（./rules）
        path_2: Path = Path.cwd().joinpath("rules")
        self.load_rules_from_folder(path_2, "rules")

        # 实例化收集到的规则类
        class_name: str
        rule_class: type[RuleTemplate]
        module_name: str
        # 收集完所有规则类后，遍历 self.rule_classes 调用 self.add_rule() 进行实例化，并向主引擎写入加载成功的日志。
        for class_name, (rule_class, module_name) in self.rule_classes.items():
            self.add_rule(rule_class)

            self.main_engine.write_log(
                msg=f"风控规则[{class_name}]加载成功，模块：{module_name}",
                source="RiskEngine"
            )
    # 扫描指定文件夹下的规则文件
    def load_rules_from_folder(self, folder_path: Path, module_name: str) -> None:
        """从文件夹加载本地工具"""
        suffix: str
        # 使用 glob 查找所有 .py、.pyd 和 .so 后缀的文件（兼容源码及编译后的 C 扩展模块
        for suffix in ["py", "pyd", "so"]:
            pathname: str = str(folder_path.joinpath(f"*.{suffix}"))

            filepath: str
            for filepath in glob(pathname):
                filename: str = Path(filepath).stem
                # 针对 .pyd/.so 会去掉 Python 版本号后缀，拼接出完整的模块路径
                # .pyd 文件：Windows 系统下的 Python 动态链接库（本质上是一个改了后缀名的 .dll 文件，即 Python Dynamic Module）。
                # .so 文件：Linux 和 macOS 系统下的共享库文件（即 Shared Object）
                if suffix in {"pyd", "so"}:
                    filename = filename.split(".")[0]       # 去掉特定版本后缀

                name: str = f"{module_name}.{filename}"
                self.load_rules_from_module(name)
    # 动态导入单个 Python 模块并提取规则类
    def load_rules_from_module(self, module_name: str) -> None:
        """从模块加载本地工具"""
        try:
            # 使用 importlib.import_module 导入模块，遍历模块内所有属性，筛选出是类对象（isinstance(value, type)）且类名以 "Rule" 结尾的成员存入 self.rule_classes
            module: ModuleType = importlib.import_module(module_name)

            name: str
            for name in dir(module):
                value: Any = getattr(module, name)
                if (
                    isinstance(value, type)
                    and name.endswith("Rule")
                ):
                    self.rule_classes[name] = (value, module_name)
        except Exception:
            msg: str = f"风控规则[{module_name}]加载失败：{traceback.format_exc()}"
            # MainEngine.write_log 不接受 level；保留该关键字，避免改变现有调用。
            log_writer: Callable[..., None] = cast(Callable[..., None], self.main_engine.write_log)
            log_writer(msg, level=ERROR, source="RiskEngine")
    # 实例化并注册单个风控规则
    # 从 self.setting 中提取该规则对应的配置字典，实例化 rule_class(self, rule_setting) 并存入 self.rules；
    # 同时将该规则的参数字典（parameters）和变量字典（variables）合并进 self.field_name_map。
    def add_rule(self, rule_class: type[RuleTemplate]) -> None:
        """注册规则"""
        rule_setting: dict = self.setting.get(rule_class.name, {})
        rule: RuleTemplate = rule_class(self, rule_setting)
        self.rules[rule.name] = rule

        # 更新字段名称映射
        self.field_name_map.update(rule.parameters)
        self.field_name_map.update(rule.variables)

    def patch_functions(self) -> None:
        """动态替换主引擎函数"""
        # 备份被替换前的原始 main_engine.send_order 方法引用。当所有风控规则检查通过后，最终调用此方法把委托真正发出去。
        self._send_order: Callable[[OrderRequest, str], str] = self.main_engine.send_order
        object.__setattr__(self.main_engine, "send_order", self.send_order)

    def register_events(self) -> None:
        """检测规则需要的事件类型并注册"""
        # 遍历所有规则，检测并缓存需要回调的规则
        rule: RuleTemplate
        for rule in self.rules.values():
            if self.needs_callback(rule, "on_tick"):
                self.tick_rules.append(rule)
            if self.needs_callback(rule, "on_order"):
                self.order_rules.append(rule)
            if self.needs_callback(rule, "on_trade"):
                self.trade_rules.append(rule)
            if self.needs_callback(rule, "on_timer"):
                self.timer_rules.append(rule)

        # 按需注册事件监听
        if self.tick_rules:
            self.event_engine.register(EVENT_TICK, self.process_tick_event)
        if self.order_rules:
            self.event_engine.register(EVENT_ORDER, self.process_order_event)
        if self.trade_rules:
            self.event_engine.register(EVENT_TRADE, self.process_trade_event)
        if self.timer_rules:
            self.event_engine.register(EVENT_TIMER, self.process_timer_event)
    # 判断某条规则是否重写了基类 RuleTemplate 的指定回调方法
    # 通过对比实例绑定方法的底层函数对象 rule_method.__func__ 与基类方法对象 base_method 的内存地址（is not），即可精确判断子类是否进行了重写。
    def needs_callback(self, rule: RuleTemplate, method_name: str) -> bool:
        """检测规则是否重写了某个回调方法"""
        rule_method: MethodType = getattr(rule, method_name)
        base_method: FunctionType = getattr(RuleTemplate, method_name)
        return rule_method.__func__ is not base_method
    # 行情事件处理器。从 event.data 取出 TickData，遍历 self.tick_rules 列表并依次调用每条规则的 on_tick(tick) 方法（例如用于基于最新价的风控检查）
    def process_tick_event(self, event: Event) -> None:
        """处理行情事件"""
        tick: TickData = event.data
        rule: RuleTemplate
        for rule in self.tick_rules:
            rule.on_tick(tick)
    # 委托事件处理器。从 event.data 取出 OrderData，遍历 self.order_rules 列表并依次调用 on_order(order)（例如用于统计委托次数、撤单率等）
    def process_order_event(self, event: Event) -> None:
        """处理委托事件"""
        order: OrderData = event.data
        rule: RuleTemplate
        for rule in self.order_rules:
            rule.on_order(order)
    # 成交事件处理器。从 event.data 取出 TradeData，遍历 self.trade_rules 列表并依次调用 on_trade(trade)（例如用于统计当日成交笔数、持仓限制等）。
    def process_trade_event(self, event: Event) -> None:
        """处理成交事件"""
        trade: TradeData = event.data
        rule: RuleTemplate
        for rule in self.trade_rules:
            rule.on_trade(trade)
    # 定时事件处理器。每秒触发一次，遍历 self.timer_rules 列表并依次调用 on_timer()（例如用于重置流控计数器、定时检查等）。
    def process_timer_event(self, event: Event) -> None:
        """处理定时事件"""
        rule: RuleTemplate
        for rule in self.timer_rules:
            rule.on_timer()
    # 替换主引擎后的新发单入口
    # 先调用 self.check_allowed(req, gateway_name) 进行风控审查；若返回 False（不通过），直接拦截并返回空字符串 ""（表示发单失败/未生成委托号）；
    # 若通过，则调用备份的原始函数 self._send_order(req, gateway_name) 正常发单。
    def send_order(self, req: OrderRequest, gateway_name: str) -> str:
        """下单请求风控检查"""
        result: bool = self.check_allowed(req, gateway_name)
        if not result:
            return ""

        return self._send_order(req, gateway_name)
    # 遍历执行所有启用的风控规则。依次检查 self.rules.values() 中 rule.active 为 True 的规则，调用 rule.check_allowed(req, gateway_name)。
    # 采用短路逻辑——只要有任意一条规则返回 False，立即返回 False 拦截该笔委托；所有启用规则都通过才返回 True。
    def check_allowed(self, req: OrderRequest, gateway_name: str) -> bool:
        """检查是否允许发单"""
        rule: RuleTemplate
        for rule in self.rules.values():
            if (
                rule.active                                         # 启用规则
                and not rule.check_allowed(req, gateway_name)       # 检查规则是否允许
            ):
                return False
        return True
    # 专用的风控拦截告警方法（通常由规则在拦截委托时调用）
    # 将信息加上 "委托被拦截，" 前缀，构造 ERROR 级别的 LogData 推送到 EVENT_LOG（显示在主界面日志栏）。
    def write_log(self, msg: str) -> None:
        """输出风控日志"""
        log: LogData = LogData(
            msg="委托被拦截，" + msg,
            level=ERROR,
            gateway_name=APP_NAME,
        )
        self.event_engine.put(Event(EVENT_LOG, log))

        # 推送风险通知事件
        self.event_engine.put(Event(EVENT_RISK_NOTIFY, msg))

        # 输出拦截日志后播放声音
        if winsound:
            winsound.PlaySound("SystemExclamation", winsound.SND_ALIAS | winsound.SND_ASYNC)
    # 透传查询方法。
    # 供各风控规则内部调用，通过主引擎查询指定合约的 ContractData（如价格最小变动价位 pricetick、合约乘数 size 等）。
    def get_contract(self, vt_symbol: str) -> ContractData | None:
        """查询合约信息（供规则调用）"""
        return self.main_engine.get_contract(vt_symbol)
    # 状态推送方法。
    # 调用 rule.get_data() 获取某条规则的当前参数与变量数据，封装为 EVENT_RISK_RULE 事件推送到事件引擎，驱动 UI 界面实时刷新该规则的状态显示。
    def put_rule_event(self, rule: RuleTemplate) -> None:
        """推送规则事件"""
        data: dict[str, Any] = rule.get_data()
        event: Event = Event(EVENT_RISK_RULE, data)
        self.event_engine.put(event)
    # 规则参数热更新与持久化方法（通常由 UI 参数修改对话框调用）。更新 self.setting 字典，调用目标规则对象的 update_setting() 使其立即生效，
    # 调用 rule.put_event() 通知界面刷新，最后通过 save_json() 将最新配置持久化写入 risk_manager_setting.json。
    def update_rule_setting(self, rule_name: str, rule_setting: dict) -> None:
        """更新指定规则的参数"""
        self.setting[rule_name] = rule_setting

        # 更新到规则对象
        rule: RuleTemplate = self.rules[rule_name]
        rule.update_setting(rule_setting)
        rule.put_event()

        # 保存配置到文件
        save_json(self.setting_filename, self.setting)

    def get_all_rule_names(self) -> list[str]:
        """获取所有规则类名"""
        return list(self.rules.keys())

    def get_rule_data(self, rule_name: str) -> dict[str, Any]:
        """获取指定规则的数据"""
        rule: RuleTemplate = self.rules[rule_name]
        return rule.get_data()

    def get_field_name(self, field: str) -> str:
        """获取字段名称"""
        name: str = self.field_name_map.get(field, field)
        return name
