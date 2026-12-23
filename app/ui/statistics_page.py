"""统计页：同一段日期内的支出分类、月度收支和每日支出趋势。"""

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QGridLayout, QLabel, QVBoxLayout, QWidget

from app.models import ValidationError
from app.money import format_money
from app.services.statistics import Report, StatisticsService
from app.ui.charts import CategoryChart, DailyChart, MonthChart
from app.ui.common import error_label, show_error
from app.ui.date_range import DateRangeBar

EMPTY = Report(0, 0, 0, [], [], [])


class StatisticsPage(QWidget):
    """打开页面时才查询和绘图，不拖慢程序启动。"""

    def __init__(
        self, statistics: StatisticsService, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._statistics = statistics
        title = QLabel("统计")
        title.setObjectName("title")
        self.dates = DateRangeBar()
        self.summary = QLabel()
        self.summary.setObjectName("summary")
        self.error = error_label()
        hint = QLabel("把鼠标移到图上可查看具体金额。CNY 账目按记账时的汇率折合。")
        hint.setObjectName("hint")
        self.category_chart = CategoryChart()
        self.month_chart = MonthChart()
        self.daily_chart = DailyChart()
        self.charts = (self.category_chart, self.month_chart, self.daily_chart)

        grid = QGridLayout()
        grid.setSpacing(12)
        grid.addWidget(self.category_chart, 0, 0)
        grid.addWidget(self.month_chart, 0, 1)
        grid.addWidget(self.daily_chart, 1, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(0, 6)
        grid.setRowStretch(1, 5)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.dates)
        layout.addWidget(self.error)
        layout.addWidget(self.summary)
        layout.addLayout(grid, stretch=1)
        layout.addWidget(hint)
        self.dates.changed.connect(self.refresh)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:  # 切换浅色、深色外观
            for chart in getattr(self, "charts", ()):
                if chart.report is not None:
                    chart.redraw()

    def refresh(self) -> None:
        self.dates.sync()
        try:
            report = self._statistics.report(*self.dates.dates())
        except ValidationError as error:
            show_error(self.error, str(error))
            self.summary.clear()
            report = EMPTY
        else:
            show_error(self.error, "")
            self.summary.setText(
                f"共 {report.count} 笔　收入合计 {format_money(report.income)}　"
                f"支出合计 {format_money(report.expense)}"
            )
        for chart in self.charts:
            chart.show_report(report)
