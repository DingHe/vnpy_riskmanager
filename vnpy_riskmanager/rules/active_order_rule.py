"""活动委托数量检查规则。"""
from vnpy.trader.object import OrderRequest, OrderData

from ..template import RuleTemplate

# ActiveOrderRule 是 VeighNa（vn.py）交易风控模块中的一个具体风控规则实现（继承自 RuleTemplate），专门用于限制账户当前同时存在的“活动委托”（即挂单/未完成委托）总数量。
# 在量化交易中，如果策略出现逻辑错误（如死循环发单、价格设置偏离导致无法成交），可能会在市场上堆积大量未成交的挂单，从而占满保证金/可用资金或触发交易所的合规风控。ActiveOrderRule 的核心作用就是：
# 实时追踪挂单：通过监听委托回报事件（on_order），动态维护当前处于活动状态（如已提交、未成交、部分成交）的委托集合。
# 发单前拦截：在每次发出新委托前（check_allowed），检查当前活动委托总数是否达到或超过预设上限（默认 50 笔）；一旦达到上限，立即拦截新委托并发出告警日志，防止挂单失控。
class ActiveOrderRule(RuleTemplate):
    """活动委托数量检查风控规则"""
    # 风控规则的唯一显示名称
    name: str = "活动委托检查"
    # 声明该规则的可配置参数映射
    parameters: dict[str, str] = {
        "active_order_limit": "活动委托上限"
    }
    # 声明该规则的运行状态变量映射
    variables: dict[str, str] = {
        "active_order_count": "活动委托数量"
    }

    def on_init(self) -> None:
        """初始化"""
        # 默认参数
        self.active_order_limit: int = 50

        # 活动委托
        # 用于缓存当前所有活动委托的字典
        # key 是委托的全局唯一编号 order.vt_orderid（格式通常为 接口名.委托号），value 是对应的 OrderData 对象
        self.active_orders: dict[str, OrderData] = {}

        # 数量统计
        self.active_order_count: int = 0

    def check_allowed(self, req: OrderRequest, gateway_name: str) -> bool:
        """检查是否允许委托"""
        if self.active_order_count >= self.active_order_limit:
            self.write_log(f"活动委托数量{self.active_order_count}达到上限{self.active_order_limit}：{req}")
            return False

        return True
    # 委托回报事件回调方法
    def on_order(self, order: OrderData) -> None:
        """委托推送"""
        # 如果委托仍处于活动状态（order.is_active() 为 True，如 SUBMITTING、NOTTRADED、PARTTRADED）：将其存入（或更新至）self.active_orders[order.vt_orderid] = order。
        if order.is_active():
            self.active_orders[order.vt_orderid] = order
        # 如果委托已结束且在字典中（如 ALLTRADED 全部成交、CANCELLED 已撤销、REJECTED 拒单）：将其从字典中移除 self.active_orders.pop(order.vt_orderid)。
        elif order.vt_orderid in self.active_orders:
            self.active_orders.pop(order.vt_orderid)
        # 重新统计并推送：将 self.active_order_count 更新为字典当前长度 len(self.active_orders)，
        # 并调用 self.put_event() 推送 EVENT_RISK_RULE 事件，通知前端 UI 界面实时刷新“活动委托数量”的显示。
        self.active_order_count = len(self.active_orders)

        self.put_event()
