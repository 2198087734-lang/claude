"""三种统计图。图形位置用浮点数，显示的金额一律由整数格罗希格式化而来。"""

import os

from app.config import CACHE_DIR

# 必须在导入 matplotlib 之前设置，避免缓存写到项目外
os.environ["MPLCONFIGDIR"] = str(CACHE_DIR / "matplotlib")
os.environ["QT_API"] = "pyside6"
(CACHE_DIR / "matplotlib").mkdir(parents=True, exist_ok=True)

import matplotlib
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter, date2num
from matplotlib.figure import Figure
from matplotlib.ticker import FuncFormatter, MaxNLocator
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from app.money import format_minor, format_money
from app.services.statistics import Report

matplotlib.rcParams["font.family"] = ["Heiti SC", "STHeiti", "Arial Unicode MS"]
matplotlib.rcParams["font.size"] = 10
matplotlib.rcParams["axes.unicode_minus"] = False
# 分类名称里的 $ 按普通文字显示，不当作数学公式
matplotlib.rcParams["text.parse_math"] = False

MAX_CATEGORIES = 8
BAR_PIXELS = 20
MAX_DAILY_BARS = 62  # 天数再多时柱子太细，改用折线
# 浅色、深色外观各用一组颜色
LIGHT = {
    "text": "#191919",
    "muted": "#666666",
    "grid": "#e4e4e4",
    "expense": "#257de0",
    "income": "#00b894",
}
DARK = {
    "text": "#efefef",
    "muted": "#9c9c9c",
    "grid": "#3a3a3a",
    "expense": "#338ced",
    "income": "#00a888",
}


def axis_number(value: float, _position=None) -> str:
    return f"{value:,.0f}".replace(",", " ") if value >= 10 else f"{value:g}"


class Chart(FigureCanvasQTAgg):
    """公共部分：配色、标题、空数据提示和鼠标悬停说明。"""

    title = ""
    _surface = ""  # 上次绘制时的背景色
    report: Report | None = None  # 基类初始化时就会触发尺寸事件，须先有默认值

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Figure(layout="constrained"))
        self.setParent(parent)
        self.setMinimumSize(260, 180)
        self.axes = self.figure.add_subplot()
        self.colors = LIGHT
        self._hovered: int | None = None
        self.mpl_connect("motion_notify_event", self._hover)
        self.mpl_connect("axes_leave_event", lambda _event: self._leave())
        self.mpl_connect("figure_leave_event", lambda _event: self._leave())

    def show_report(self, report: Report) -> None:
        self.report = report
        self.redraw()

    def follow_appearance(self) -> None:
        if self.report is not None and self._surface != self._window_color().name():
            self.redraw()

    @staticmethod
    def _window_color() -> QColor:
        # 画布自身的调色板固定为白色，要取整个程序的
        return QApplication.palette().window().color()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.report is not None:
            self.redraw()  # 柱宽按像素限制，尺寸变化后需要重算

    def redraw(self) -> None:
        surface = self._window_color()
        self._surface = surface.name()
        self.colors = DARK if surface.lightness() < 128 else LIGHT
        self._hovered = None
        self.figure.set_facecolor(surface.name())
        axes = self.axes
        axes.clear()
        axes.set_axis_on()
        axes.set_facecolor(surface.name())
        axes.set_title(self.title, loc="left", color=self.colors["text"], fontsize=11)
        axes.tick_params(colors=self.colors["muted"], length=0, labelsize=9)
        axes.set_axisbelow(True)
        for spine in axes.spines.values():
            spine.set_visible(False)
        if self.has_data():
            self.plot()
        else:
            axes.set_axis_off()
            axes.text(
                0.5,
                0.5,
                "这段时间没有可显示的数据",
                transform=axes.transAxes,
                ha="center",
                va="center",
                color=self.colors["muted"],
            )
        self.draw_idle()

    def _value_axis(self, axis, name: str) -> None:
        axis.set_major_locator(MaxNLocator(nbins=4, min_n_ticks=2))
        axis.set_major_formatter(FuncFormatter(axis_number))
        self.axes.grid(axis=name, color=self.colors["grid"], linewidth=0.8)

    def _hover(self, event) -> None:
        index = None
        if event.inaxes is self.axes and self.report and self.has_data():
            index = self.index_at(event.xdata, event.ydata)
        if index is None:
            self._leave()
        elif index != self._hovered:
            self._hovered = index
            self.highlight(index)
            QToolTip.showText(QCursor.pos(), self.describe(index), self)

    def _leave(self) -> None:
        if self._hovered is not None:
            self._hovered = None
            self.highlight(None)
            QToolTip.hideText()

    # ---- 由各图实现 ----

    def has_data(self) -> bool:
        raise NotImplementedError

    def plot(self) -> None:
        raise NotImplementedError

    def index_at(self, x: float, y: float) -> int | None:
        raise NotImplementedError

    def describe(self, index: int) -> str:
        raise NotImplementedError

    def highlight(self, index: int | None) -> None:
        """突出悬停位置；默认不处理。"""


class CategoryChart(Chart):
    title = "支出分类（PLN）"

    def has_data(self) -> bool:
        return bool(self.report.categories)

    def bars(self) -> list[tuple[str, int, str]]:
        """（名称, 金额, 说明）；分类太多时把金额小的合并成一条。"""
        totals = self.report.categories
        shown = (
            totals if len(totals) <= MAX_CATEGORIES else totals[: MAX_CATEGORIES - 1]
        )
        rows = [(t.category.name, t.amount, t.share) for t in shown]
        rest = totals[len(shown) :]
        if rest:
            detail = "\n".join(
                f"{t.category.name} {format_money(t.amount)}（{t.share}）" for t in rest
            )
            rows.append(
                (f"其余 {len(rest)} 类", self.report.rest_of(len(shown)), detail)
            )
        return rows

    def plot(self) -> None:
        rows = self.bars()
        slots = max(len(rows), 5)
        height = min(0.65, BAR_PIXELS * slots / max(self.height() - 70, 1))
        amounts = [amount / 100 for _, amount, _ in rows]
        self.axes.barh(
            range(len(rows)), amounts, height=height, color=self.colors["expense"]
        )
        for i, (_, amount, _) in enumerate(rows):
            self.axes.annotate(
                format_minor(amount),
                (amount / 100, i),
                xytext=(5, 0),
                textcoords="offset points",
                va="center",
                fontsize=9,
                color=self.colors["text"],
            )
        self.axes.set_yticks(range(len(rows)), [name for name, _, _ in rows])
        self.axes.tick_params(axis="y", colors=self.colors["text"])
        self.axes.set_ylim(slots - 0.5, -0.5)
        self.axes.set_xlim(0, max(amounts) * 1.25)  # 给金额文字留位置
        self.axes.set_xticks([])  # 每条都标了金额，不再需要刻度

    def index_at(self, x: float, y: float) -> int | None:
        index = round(y)
        return index if 0 <= index < len(self.bars()) else None

    def describe(self, index: int) -> str:
        name, amount, note = self.bars()[index]
        return f"{name}：{format_money(amount)}\n{note}"


class MonthChart(Chart):
    title = "月度收支（PLN）"

    def has_data(self) -> bool:
        return bool(self.report.months)

    def plot(self) -> None:
        months = self.report.months
        slots = max(len(months), 3)
        width = min(0.32, BAR_PIXELS * slots / max(self.width() - 80, 1))
        gap = width * 0.55
        for name, key, side in (("收入", "income", -1), ("支出", "expense", 1)):
            values = [getattr(month, key) for month in months]
            self.axes.bar(
                [i + side * gap for i in range(len(months))],
                [value / 100 for value in values],
                width=width,
                color=self.colors[key],
                label=name,
            )
            if len(months) > 3:
                continue  # 月份多时文字会重叠，改看悬停说明
            for i, value in enumerate(values):
                self.axes.annotate(
                    format_minor(value),
                    (i + side * 0.02, value / 100),
                    xytext=(0, 3),
                    textcoords="offset points",
                    ha="right" if side < 0 else "left",
                    fontsize=9,
                    color=self.colors["text"],
                )
        step = -(-len(months) // 8)
        ticks = range(0, len(months), step)
        self.axes.set_xticks(ticks, [months[i].month for i in ticks])
        middle = (len(months) - 1) / 2
        self.axes.set_xlim(middle - slots / 2, middle + slots / 2)
        top = max(max(month.income, month.expense) for month in months) / 100
        self.axes.set_ylim(0, max(top * 1.15, 1))  # 给柱顶的金额留位置
        self._value_axis(self.axes.yaxis, "y")
        self.axes.legend(
            loc="lower right",
            bbox_to_anchor=(1, 1),
            ncols=2,
            frameon=False,
            fontsize=9,
            labelcolor=self.colors["text"],
            borderaxespad=0.2,
        )

    def index_at(self, x: float, y: float) -> int | None:
        index = round(x)
        return index if 0 <= index < len(self.report.months) else None

    def describe(self, index: int) -> str:
        month = self.report.months[index]
        return (
            f"{month.month}\n收入 {format_money(month.income)}\n"
            f"支出 {format_money(month.expense)}"
        )


class DailyChart(Chart):
    title = "每日支出趋势（PLN，含固定支出）"

    def has_data(self) -> bool:
        return bool(self.report.expense)

    def plot(self) -> None:
        days = self.report.days
        x = [date2num(day.day) for day in days]
        y = [day.expense / 100 for day in days]
        color = self.colors["expense"]
        if len(days) <= MAX_DAILY_BARS:
            slots = max(len(days), 7)
            width = min(0.7, BAR_PIXELS * slots / max(self.width() - 80, 1))
            self.axes.bar(x, y, width=width, color=color)
        else:
            self.axes.fill_between(x, y, color=color, alpha=0.1, linewidth=0)
            self.axes.plot(x, y, color=color, linewidth=1.2, solid_joinstyle="round")
        self._line = self.axes.axvline(x[0], color=self.colors["muted"], linewidth=1)
        (self._dot,) = self.axes.plot(
            x[:1],
            y[:1],
            "o",
            color=color,
            markersize=8,
            markeredgecolor=self.figure.get_facecolor(),
            markeredgewidth=2,
        )
        self._line.set_visible(False)
        self._dot.set_visible(False)
        spare = max(7 - len(days), 0) / 2 + 0.6  # 天数很少时两侧留白，柱子不会过宽
        self.axes.set_xlim(x[0] - spare, x[-1] + spare)
        self.axes.set_ylim(0, max(y) * 1.1)
        if len(days) <= 7:
            self.axes.set_xticks(x, [f"{day.day:%m-%d}" for day in days])
        else:
            locator = AutoDateLocator(minticks=4, maxticks=10)
            self.axes.xaxis.set_major_locator(locator)
            self.axes.xaxis.set_major_formatter(
                ConciseDateFormatter(
                    locator,
                    formats=["%Y", "%Y-%m", "%m-%d", "%H:%M", "%H:%M", "%S"],
                    zero_formats=["", "%Y-%m", "%m-%d", "%m-%d", "%H:%M", "%H:%M"],
                    show_offset=False,
                )
            )
        self._value_axis(self.axes.yaxis, "y")

    def index_at(self, x: float, y: float) -> int | None:
        index = round(x - date2num(self.report.days[0].day))
        return min(max(index, 0), len(self.report.days) - 1)

    def describe(self, index: int) -> str:
        day = self.report.days[index]
        return f"{day.day}：{format_money(day.expense)}"

    def highlight(self, index: int | None) -> None:
        for mark in (self._line, self._dot):
            mark.set_visible(index is not None)
        if index is not None:
            day = self.report.days[index]
            x = date2num(day.day)
            self._line.set_xdata([x, x])
            self._dot.set_data([x], [day.expense / 100])
        self.draw_idle()
