"""最小 Prometheus 指标注册表：只用标准库，进程内、线程安全。

刻意不引第三方：只有计数器 / 仪表 / 直方图三种，够 demo 的抓取口径。
"""
import threading
import time  # noqa: F401  （保留给调用方按需计时）

_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60)

_lock = threading.Lock()
_types = {}      # name -> "counter" | "gauge" | "histogram"
_counters = {}   # name -> {labels: value}
_gauges = {}     # name -> {labels: value}
_hists = {}      # name -> {labels: [count, sum, [各桶计数]]}


def _key(labels: dict) -> tuple:
    return tuple(sorted((str(k), str(v)) for k, v in labels.items()))


def _esc(value) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def _fmt_labels(labels: tuple) -> str:
    if not labels:
        return ""
    return "{" + ",".join(f'{k}="{_esc(v)}"' for k, v in sorted(labels)) + "}"


def _fmt(value) -> str:
    if isinstance(value, int):
        return str(value)
    return repr(float(value))


def _fmt_le(value: float) -> str:
    return "%g" % value


def inc(name: str, value=1, **labels) -> None:
    key = _key(labels)
    with _lock:
        _types.setdefault(name, "counter")
        series = _counters.setdefault(name, {})
        series[key] = series.get(key, 0) + value


def set_gauge(name: str, value, **labels) -> None:
    key = _key(labels)
    with _lock:
        _types.setdefault(name, "gauge")
        _gauges.setdefault(name, {})[key] = value


def observe(name: str, value, **labels) -> None:
    key = _key(labels)
    with _lock:
        _types.setdefault(name, "histogram")
        series = _hists.setdefault(name, {})
        state = series.get(key)
        if state is None:
            state = [0, 0.0, [0] * len(_BUCKETS)]
            series[key] = state
        state[0] += 1
        state[1] += float(value)
        for i, upper in enumerate(_BUCKETS):
            if value <= upper:
                state[2][i] += 1
                break


def render() -> str:
    """Prometheus 文本格式；同名指标按名字排序、标签按字母序，输出稳定。"""
    lines = []
    with _lock:
        for name in sorted(_types):
            kind = _types[name]
            lines.append(f"# TYPE {name} {kind}")
            if kind == "counter":
                for labels, value in sorted(_counters.get(name, {}).items()):
                    lines.append(f"{name}{_fmt_labels(labels)} {_fmt(value)}")
            elif kind == "gauge":
                for labels, value in sorted(_gauges.get(name, {}).items()):
                    lines.append(f"{name}{_fmt_labels(labels)} {_fmt(value)}")
            else:
                for labels, (count, total, buckets) in sorted(
                    _hists.get(name, {}).items()
                ):
                    cumulative = 0
                    for i, upper in enumerate(_BUCKETS):
                        cumulative += buckets[i]
                        le = labels + (("le", _fmt_le(upper)),)
                        lines.append(
                            f"{name}_bucket{_fmt_labels(le)} {cumulative}"
                        )
                    lines.append(
                        f'{name}_bucket{_fmt_labels(labels + (("le", "+Inf"),))} {count}'
                    )
                    lines.append(f"{name}_sum{_fmt_labels(labels)} {_fmt(total)}")
                    lines.append(f"{name}_count{_fmt_labels(labels)} {count}")
    return "\n".join(lines) + ("\n" if lines else "")


def reset() -> None:
    """清空全部注册状态（测试用）。"""
    with _lock:
        _types.clear()
        _counters.clear()
        _gauges.clear()
        _hists.clear()
