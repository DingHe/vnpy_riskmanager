"""风控规则模板。"""
from typing import TYPE_CHECKING, Any

from vnpy.trader.object import OrderRequest, TickData, OrderData, TradeData, ContractData

if TYPE_CHECKING:
    from .engine import RiskEngine

# RuleTemplate 是 VeighNa（vn.py）交易风控模块（vnpy_riskmanager）中所有风控规则的基类（模板类）
# 风控引擎本身不写死任何具体的风控逻辑（比如“单笔最大委托量”、“每秒撤单次数限制”等），而是通过插件化方式动态加载继承自 RuleTemplate 的子类。RuleTemplate 的核心作用包括：
# 统一接口规范：规定了所有风控规则必须具备的基础数据结构（名称、参数、变量）和生命周期/事件回调接口（on_init、on_tick、on_order、on_trade、on_timer、check_allowed）。
# 配合引擎按需回调：RiskEngine.needs_callback() 会把子类的回调方法与 RuleTemplate 的原方法进行比对，从而判断子类是否重写了某个事件回调，实现按需注册和性能隔离。
# 内置通用能力：为所有规则统一注入“启用规则（active）”开关，并提供与 RiskEngine 交互的便捷方法（查合约、写日志、推事件、更新参数、导出状态快照）。
class RuleTemplate:
    """风控规则模板"""

    # 风控规则名称
    # 风控规则的唯一名称（通常是可读的中文名，如 "流控规则"、"单笔委托限制"）。
    # RiskEngine 用它作为 self.rules 字典和 risk_manager_setting.json 配置文件中的主键，UI 界面也用它来标识规则。
    name: str = ""

    # 参数字段和名称
    # 规则的可配置参数字段映射字典。key 是实例中对应的属性英文名（如 "order_flow_limit"），value 是显示在前端 UI 上的中文名（如 "委托流控上限"）
    # 在 __init__ 中会自动在最前面加入 {"active": "启用规则"}，确保每条规则都有一个默认的启用/停用开关。
    parameters: dict[str, str] = {}

    # 变量字段和名称
    # 规则的运行状态变量字段映射字典。
    # key 是实例中对应的属性英文名（如 "order_flow_count"），value 是显示在前端 UI 上的中文名（如 "当前委托流控计数"）。这些变量一般只用于实时监控展示，不支持用户手动修改。
    variables: dict[str, str] = {}

    def __init__(self, risk_engine: "RiskEngine", setting: dict) -> None:
        """构造函数"""
        # 绑定风控引擎对象
        # 绑定创建该规则的 RiskEngine 引擎实例引用
        self.risk_engine: RiskEngine = risk_engine

        # 添加启用状态参数
        self.active: bool = True

        parameters: dict[str, str] = {
            "active": "启用规则"
        }
        parameters.update(self.parameters)
        self.parameters = parameters

        # 初始化规则
        # 调用 self.on_init() 让子类完成自定义属性/变量的初始化
        self.on_init()

        # 更新规则参数
        # 将配置文件中保存的参数覆盖写入当前实例。
        self.update_setting(setting)

    def write_log(self, msg: str) -> None:
        """输出风控日志"""
        self.risk_engine.write_log(msg)
    # 更新风控规则的参数值
    def update_setting(self, rule_setting: dict) -> None:
        """更新风控规则参数"""
        name: str
        for name in self.parameters.keys():
            # 如果传入的 rule_setting 字典中包含该参数名，就通过反射 setattr(self, name, value) 动态更新到规则实例对应的属性上。不在 self.parameters 中的多余键会被忽略。
            if name in rule_setting:
                value: object = rule_setting[name]
                setattr(self, name, value)
    # 核心风控拦截方法
    # 当有委托准备发出时，RiskEngine 会调用此方法。传入委托请求对象 req 和接口名 gateway_name。
    # 模板默认返回 True（全部放行）；子类重写此方法，在触发风控阈值时调用 self.write_log() 记录原因并返回 False 以拦截委托。
    def check_allowed(self, req: OrderRequest, gateway_name: str) -> bool:
        """检查是否允许委托"""
        return True
    # 规则初始化钩子方法
    def on_init(self) -> None:
        """初始化"""
        pass

    def on_tick(self, tick: TickData) -> None:
        """行情推送"""
        pass

    def on_order(self, order: OrderData) -> None:
        """委托推送"""
        pass

    def on_trade(self, trade: TradeData) -> None:
        """成交推送"""
        pass

    def on_timer(self) -> None:
        """定时推送（每秒触发）"""
        pass

    def get_contract(self, vt_symbol: str) -> ContractData | None:
        """查询合约信息"""
        return self.risk_engine.get_contract(vt_symbol)

    def put_event(self) -> None:
        """推送数据更新事件"""
        self.risk_engine.put_rule_event(self)

    def get_data(self) -> dict[str, Any]:
        """获取数据"""
        parameters: dict[str, Any] = {}
        name: str
        for name in self.parameters.keys():
            value: Any = getattr(self, name)
            parameters[name] = value

        variables: dict[str, Any] = {}
        for name in self.variables.keys():
            value = getattr(self, name)
            variables[name] = value

        data: dict[str, Any] = {
            "name": self.name,
            "class_name": self.__class__.__name__,
            "parameters": parameters,
            "variables": variables
        }
        return data
