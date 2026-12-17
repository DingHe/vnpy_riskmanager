# The MIT License (MIT)
#
# Copyright (c) 2015-present, Xiaoyou Chen
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""交易风控应用包。"""

from pathlib import Path

from vnpy.trader.app import BaseApp

from .engine import RiskEngine, APP_NAME


__all__ = [
    "RiskEngine",
    "APP_NAME",
    "RiskManagerApp",
]

__version__ = "2.0.1"

# 在 vn.py 的插件化架构中，每一个功能模块（如 CTA策略、组合策略、交易风控等）都需要一个继承自 BaseApp 的类，
# 本身不包含具体的风控业务逻辑（具体的逻辑在 RiskEngine 中），而是作为框架加载该模块的“清单/元数据描述器（Manifest）”。它的核心作用包括：
# 向主引擎（MainEngine）注册：通过 main_engine.add_app(RiskManagerApp) 调用时，主引擎会读取该类的属性，自动实例化并挂载对应的核心引擎 RiskEngine。
# 向图形界面（MainWindow）注册：主窗口会读取该类的名称、图标、模块路径和窗口类名，在界面顶部菜单栏（“功能”）自动生成“交易风控”的入口按钮及图标，并在用户点击时动态加载对应的 UI 界面（RiskManager）。
class RiskManagerApp(BaseApp):
    """交易风控应用。"""
    # 应用的唯一内部标识名称（在 vnpy_riskmanager 中通常定义为字符串 "RiskManager"）
    app_name: str = APP_NAME
    # 当前模块所在的 Python 包/模块路径字符串（即 "vnpy_riskmanager"）
    # 供 vn.py 的主窗口（MainWindow）在需要打开 UI 界面时进行动态导入（Dynamic Import）
    app_module: str = __module__
    # 当前 RiskManagerApp 所在文件（通常是 __init__.py）的父目录绝对路径（pathlib.Path 对象）。
    app_path: Path = Path(__file__).parent
    # 应用在前端界面上展示给用户的中文名称。
    display_name: str = "交易风控"
    # 该应用对应的核心业务引擎类（类型注解为 RiskEngine 类本身，而非实例）。
    engine_class: type[RiskEngine] = RiskEngine
    widget_name: str = "RiskManager"
    icon_name: str = str(app_path.joinpath("ui", "rm.ico"))
