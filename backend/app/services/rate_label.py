"""率 → 域标签的唯一出口（F13：凡随样本域变化的率，必须自带域）。

出处与口径（`20260926-1230` 派单 §二）：标签形态**复用** `20260925-1957` 交付件
`00-Inbox/Pending-Review/2026-09-26-cbworker-fliprate-domain-label.py` 的
`format_rate()` / `LABEL_TMPL`（形态 `%@[域=…|定义=…|n=…]`），**不造第二套**
⇒ 本模块即那套的**生产落地**（逐字搬入，含 `[REHEARSAL]` 无关的自检门），
供两处共用：
  - `app/services/regime_gate.py::full_sample_flip_check()`（生产返回值带域）
  - `scripts/shadow_report.py`（报告通道 11 处带标签）

为什么必须落成一个模块：`flip_pct` 的病是「**域隐式**」（域由传入样本决定），
若生产返回值与报告各写一份标签成型逻辑，很快会长出两套形态 ⇒ 又把病引回来。
"""
from __future__ import annotations

import re

# ① 既有切法（唯一复写点；`how` 里必须写「怎么切」而不是只写名字）
LABEL_TMPL = '%@[域={domain}|定义={how}|n={n}]'


class RateLabelError(ValueError):
    """域标签三件不齐 —— 禁止印出裸率。"""


# ② 唯一出口
def format_rate(value_pct, *, domain, how, n) -> str:
    """率 → 带域标签的一行；三件缺一即 raise（结构上印不出裸率）。

    形态：`12.34%@[域=<域名>|定义=<怎么切>|n=<样本量>]`
    """
    if value_pct is None:
        raise RateLabelError('拒绝印裸率：value_pct=None（n=0 须说明，不得印率）')
    if not domain:
        raise RateLabelError('域标签缺「域名」')
    if not how:
        raise RateLabelError('域标签缺「域定义（怎么切）」')
    if not isinstance(n, int) or n <= 0:
        raise RateLabelError('域标签缺「样本量 n」')
    return '%.2f%s' % (float(value_pct), LABEL_TMPL.format(domain=domain, how=how, n=n))


def label_only(*, domain, how, n) -> str:
    """只要标签、不要值（给「域声明行」/「非率数值（倍数）」用）。

    ⚠ 必须由 `LABEL_TMPL` 渲染后**去掉开头的 `%`**，不许手写一份等价串 ——
    手写就是"第二套形态"，`LABEL_TMPL` 一变两处就漂移（`how` 里的 `%` 不能被去掉，
    故用 `lstrip('%')` 只去模板那个前导 `%`）。
    """
    if not domain or not how:
        raise RateLabelError('域标签缺「域名」或「域定义（怎么切）」')
    if not isinstance(n, int) or n <= 0:
        raise RateLabelError('域标签缺「样本量 n」')
    return LABEL_TMPL.format(domain=domain, how=how, n=n).lstrip('%')


# ③ 门（与 1957 交付件同源：用来证明「加域标签那一行」真的能红）
RATE_RE = re.compile(r'\d+(?:\.\d+)?\s?%')
# ⚠ 真因（1957 连误诊 2 次才定位）：`format_rate` 输出是 `25.00` + `%@[..]`，
#   `%` 与 `[` 之间**还有一个 `@`**；且域定义天然含 `]`（区间写法 `∈[0,125]`），
#   故字符类不能用 `[^|\]]+`，改用非贪婪 `.+?`、仅禁 `|`。
LABEL_RE = re.compile(r'@\[域=.+?\|定义=.+?\|n=\d+\]')


def guard_text(text) -> list[tuple[int, str, str]]:
    """返回 [(行号, 行, 原因)]；空 = 通过（每个率后须紧贴域标签）。"""
    bad = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in RATE_RE.finditer(line):
            if not LABEL_RE.match(line, m.end()):
                bad.append((i, line.strip()[:70], '裸率（无紧贴域标签）'))
    return bad
