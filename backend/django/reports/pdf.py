"""Physician-facing ECG report PDF.

The report is intentionally clinical, not an engineering summary: patient
identification, measurements, representative ECG strips, automated findings,
impression, recommendations and a signature footer. Model evaluation, metrics,
thresholds, artifact hashes and preprocessing details stay in the application's
Model Evaluation and Technical Details views; they are not printed here.

The PDF writer remains dependency-free (standard PDF fonts and vector drawing).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable

PAGE_WIDTH = 595.28
PAGE_HEIGHT = 841.89
MARGIN = 44.0
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN

INK = (0.06, 0.09, 0.10)
MUTED = (0.34, 0.40, 0.42)
ACCENT = (0.05, 0.46, 0.43)
RULE = (0.78, 0.84, 0.84)
LIGHT = (0.965, 0.980, 0.980)
SOFT = (0.985, 0.992, 0.992)
WARN = (0.62, 0.34, 0.04)
GRID_MINOR = (0.905, 0.940, 0.940)
GRID_MAJOR = (0.825, 0.885, 0.885)
TRACE = (0.045, 0.235, 0.245)


def _escape(text: str) -> str:
    cleaned = (
        str(text)
        .replace("\u2014", "-")
        .replace("\u2013", "-")
        .replace("\u2212", "-")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .encode("latin-1", errors="replace")
        .decode("latin-1")
    )
    return (
        cleaned.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def _num(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _color(rgb: tuple[float, float, float]) -> str:
    return " ".join(_num(channel) for channel in rgb)


@dataclass
class _Page:
    content: list[str] = field(default_factory=list)


class _PDF:
    def __init__(self) -> None:
        self.pages: list[_Page] = []
        self._page = _Page()
        self.pages.append(self._page)

    def _add(self, command: str) -> None:
        self._page.content.append(command)

    def text(
        self,
        x: float,
        y: float,
        value: str,
        *,
        size: float = 9.0,
        font: str = "F1",
        color: tuple[float, float, float] = INK,
    ) -> None:
        self._add(
            f"BT /{font} {_num(size)} Tf {_color(color)} rg "
            f"1 0 0 1 {_num(x)} {_num(y)} Tm ({_escape(value)}) Tj ET"
        )

    def line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        *,
        color: tuple[float, float, float] = RULE,
        width: float = 0.6,
    ) -> None:
        self._add(
            f"q {_color(color)} RG {_num(width)} w "
            f"{_num(x1)} {_num(y1)} m {_num(x2)} {_num(y2)} l S Q"
        )

    def rect(
        self,
        x: float,
        y: float,
        width: float,
        height: float,
        *,
        fill: tuple[float, float, float] | None = None,
        stroke: tuple[float, float, float] | None = None,
        line_width: float = 0.6,
    ) -> None:
        commands = ["q"]
        if fill is not None:
            commands.append(f"{_color(fill)} rg")
        if stroke is not None:
            commands.append(f"{_color(stroke)} RG {_num(line_width)} w")
        commands.append(f"{_num(x)} {_num(y)} {_num(width)} {_num(height)} re")
        commands.append(
            "B" if fill is not None and stroke is not None else ("f" if fill else "S")
        )
        commands.append("Q")
        self._add(" ".join(commands))

    def circle(
        self,
        x: float,
        y: float,
        radius: float,
        *,
        fill: tuple[float, float, float] = ACCENT,
    ) -> None:
        k = 0.5523 * radius
        self._add(
            f"q {_color(fill)} rg {_num(x + radius)} {_num(y)} m "
            f"{_num(x + radius)} {_num(y + k)} {_num(x + k)} {_num(y + radius)} "
            f"{_num(x)} {_num(y + radius)} c "
            f"{_num(x - k)} {_num(y + radius)} {_num(x - radius)} {_num(y + k)} "
            f"{_num(x - radius)} {_num(y)} c "
            f"{_num(x - radius)} {_num(y - k)} {_num(x - k)} {_num(y - radius)} "
            f"{_num(x)} {_num(y - radius)} c "
            f"{_num(x + k)} {_num(y - radius)} {_num(x + radius)} {_num(y - k)} "
            f"{_num(x + radius)} {_num(y)} c f Q"
        )

    def polyline(
        self,
        points: Iterable[tuple[float, float]],
        *,
        color: tuple[float, float, float] = TRACE,
        width: float = 0.8,
    ) -> None:
        items = list(points)
        if len(items) < 2:
            return
        x0, y0 = items[0]
        commands = [
            "q",
            f"{_color(color)} RG",
            f"{_num(width)} w",
            "1 j 1 J",
            f"{_num(x0)} {_num(y0)} m",
        ]
        for x, y in items[1:]:
            commands.append(f"{_num(x)} {_num(y)} l")
        commands.append("S Q")
        self._add(" ".join(commands))

    def new_page(self) -> None:
        self._page = _Page()
        self.pages.append(self._page)

    def build(self, *, title: str, author: str) -> bytes:
        objects: dict[int, bytes] = {}
        objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objects[2] = b""
        objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        objects[4] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
        objects[5] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"

        page_ids: list[int] = []
        for index, page in enumerate(self.pages):
            content_id = 7 + index * 2
            page_id = content_id + 1
            page_ids.append(page_id)
            stream = "\n".join(page.content).encode("latin-1", errors="replace")
            objects[content_id] = (
                b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
                + stream
                + b"\nendstream"
            )
            objects[page_id] = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_num(PAGE_WIDTH)} {_num(PAGE_HEIGHT)}] "
                f"/Contents {content_id} 0 R "
                "/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> >>"
            ).encode("ascii")

        kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode(
            "ascii"
        )
        info = (
            f"<< /Title ({_escape(title)}) /Author ({_escape(author)}) "
            f"/Creator ({_escape(author)}) /Producer ({_escape(author)}) "
            f"/CreationDate (D:{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}Z) >>"
        ).encode("latin-1")
        objects[6] = info

        ordered = [objects[key] for key in sorted(objects)]
        output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for number, body in enumerate(ordered, start=1):
            offsets.append(len(output))
            output += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        xref_offset = len(output)
        output += f"xref\n0 {len(ordered) + 1}\n".encode("ascii")
        output += b"0000000000 65535 f \n"
        for offset in offsets[1:]:
            output += f"{offset:010d} 00000 n \n".encode("ascii")
        output += (
            f"trailer\n<< /Size {len(ordered) + 1} /Root 1 0 R /Info 6 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
        return bytes(output)


# --- formatting -----------------------------------------------------------


def _wrap(text: str, max_chars: int) -> list[str]:
    words = str(text).split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


def _format_datetime(value) -> str:
    if not value:
        return "Not recorded"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    local = parsed.astimezone()
    hour = local.hour % 12 or 12
    return (
        f"{local.day} {local.strftime('%b %Y')}, "
        f"{hour}:{local.minute:02d} {local.strftime('%p').lower()}"
    )


def _duration_text(value) -> str:
    try:
        seconds = float(value or 0)
    except (TypeError, ValueError):
        return "Not recorded"
    if seconds <= 0:
        return "Not recorded"
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes, remaining = divmod(int(round(seconds)), 60)
    return f"{minutes} min {remaining} s"


def _num_text(value, digits: int = 1, suffix: str = "", fallback: str = "Not available") -> str:
    try:
        if value is None:
            return fallback
        return f"{float(value):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return fallback


def _percent_text(value, digits: int = 1, fallback: str = "Not available") -> str:
    return _num_text(value, digits, "%", fallback)


def _status_text(value) -> str:
    text = str(value or "").strip().lower()
    return {
        "good": "Good",
        "fair": "Fair",
        "poor": "Poor",
        "unusable": "Unusable",
        "unavailable": "Not available",
        "insufficient_data": "Insufficient signal",
        "non_af": "Not detected",
        "afib": "Suspected atrial fibrillation",
        "negative": "No pattern identified",
        "positive": "Pattern flagged",
        "limited": "Limited assessment",
    }.get(text, text.capitalize() if text else "Not available")


def _age_sex(patient: dict) -> str:
    age = patient.get("age")
    sex = str(patient.get("sex") or "").strip().lower()
    bits: list[str] = []
    if age is not None:
        bits.append(f"{age} y")
    if sex and sex != "unknown":
        bits.append(sex.capitalize())
    return " / ".join(bits) if bits else "Not recorded"


def _recording_type(payload: dict) -> str:
    simulation = payload.get("simulation") or {}
    if simulation:
        label = simulation.get("label") or simulation.get("scenario")
        if simulation.get("kind") == "csv":
            return f"Simulated - CSV replay ({label})" if label else "Simulated - CSV replay"
        return f"Simulated - {label} scenario" if label else "Simulated recording"
    source = str((payload.get("recording") or {}).get("input_source") or "").lower()
    return {
        "device": "Device acquisition",
        "csv": "CSV recording",
        "simulator": "Simulator",
    }.get(source, "Device acquisition")


def _lead_text(payload: dict) -> str:
    abnormality = payload.get("abnormality") or {}
    lead = str(abnormality.get("lead") or "").strip()
    status = str(abnormality.get("lead_status") or "").strip().lower()
    if not lead:
        return "Not recorded"
    if status == "verified":
        return f"Lead {lead} (placement documented)"
    return f"Lead {lead} (placement unverified)"


def _quality_not_assessed(payload: dict) -> bool:
    quality = (payload.get("signal") or {}).get("quality") or {}
    return (
        payload.get("quality_assessed") is False
        or quality.get("assessed") is False
        or str(quality.get("status") or "") == "not_assessed"
    )


def _quality_label(payload: dict) -> str:
    quality = (payload.get("signal") or {}).get("quality") or {}
    if _quality_not_assessed(payload):
        return "Not assessed"
    status = _status_text(quality.get("status") or quality.get("level"))
    gate = quality.get("gate_applied") is not False
    if gate:
        usable = quality.get("usable_percentage")
        return f"{status} ({_percent_text(usable)} usable)" if usable is not None else status
    diagnostic = quality.get("diagnostic_usable_percentage")
    if diagnostic is not None:
        return f"{status} ({_percent_text(diagnostic)} clean; 100% analysed)"
    return f"{status} (gate disabled)"


def _afib_assessment(payload: dict) -> tuple[str, str]:
    rhythm = payload.get("rhythm") or {}
    quality = (payload.get("signal") or {}).get("quality") or {}
    status = str(rhythm.get("status") or "").lower()
    coverage = rhythm.get("coverage_percentage")
    if quality.get("usable") is False or str(quality.get("status") or "") == "unusable":
        return "Not assessed (insufficient signal)", "Not assessable"
    if not rhythm or rhythm.get("available") is False or status == "unavailable":
        return "Not assessed", "Not available"
    if status == "insufficient_data":
        return "Not assessed (insufficient signal)", "Not assessable"
    if status == "afib":
        percentage = rhythm.get("flagged_percentage_of_analyzed")
        seconds = rhythm.get("flagged_seconds")
        if percentage is not None and seconds is not None:
            duration = f"{_percent_text(percentage)} of analysed recording ({_num_text(seconds, 1, ' s')})"
        elif percentage is not None:
            duration = f"{_percent_text(percentage)} of analysed recording"
        else:
            duration = "Present in the analysed recording"
        return "Suspected atrial fibrillation", duration
    if rhythm.get("coverage_limited"):
        return (
            "Inconclusive (limited coverage)",
            f"Not assessable ({_percent_text(coverage)} analysed)",
        )
    if status == "non_af":
        return "Not detected", "0 s"
    return _status_text(status), "Not available"


def _beat_text(section: dict) -> str:
    if not section:
        return "Not assessed"
    status = str(section.get("status") or "").lower()
    if section.get("available") is False or status == "unavailable":
        return "Not assessed (analysis unavailable)"
    if status == "insufficient_data":
        return "Not assessed (insufficient signal)"
    count = section.get("count")
    if count is None:
        return "Not assessed"
    if count == 0:
        return "None suspected"
    analyzed = section.get("analyzed_beats")
    burden = section.get("burden_percent")
    noun = "beat" if int(count) == 1 else "beats"
    if analyzed:
        burden_text = _percent_text(burden) if burden is not None else "burden not available"
        return f"{int(count)} {noun}, {burden_text} burden ({int(analyzed)} analysed)"
    return f"{int(count)} {noun}"


def _morphology_text(payload: dict) -> str:
    abnormality = payload.get("abnormality") or {}
    status = str(abnormality.get("status") or "").lower()
    if not abnormality or abnormality.get("available") is False or status == "unavailable":
        return "Not assessed"
    if status == "insufficient_data":
        return "Not assessed (insufficient signal)"
    if (status == "limited" or abnormality.get("lead_verified") is False
            or abnormality.get("lead_status") not in (None, "verified")
            or str(abnormality.get("reliability") or "").startswith("limited")):
        return "Limited assessment (lead/calibration unverified)"
    categories = [str(item) for item in abnormality.get("positive_categories") or []]
    if status == "positive" and categories:
        return "Patterns suggesting " + ", ".join(categories) + "; limited by lead and calibration"
    if abnormality.get("normal_pattern") is True:
        return "NORM pattern; no abnormality pattern identified (lead/calibration unverified)"
    return "No morphology abnormality pattern identified (lead/calibration unverified)"


def _has_ectopy(payload: dict) -> bool:
    for key in ("pvc", "pac"):
        section = payload.get(key) or {}
        if (section.get("count") or 0) > 0:
            return True
    return False


def _impression(payload: dict) -> str:
    quality = (payload.get("signal") or {}).get("quality") or {}
    rhythm = payload.get("rhythm") or {}
    status = str(rhythm.get("status") or "").lower()
    pvc = payload.get("pvc") or {}
    pac = payload.get("pac") or {}
    ectopy = []
    if (pvc.get("count") or 0) > 0:
        count = int(pvc["count"])
        ectopy.append(f"{count} suspected {'PVC' if count == 1 else 'PVCs'}")
    if (pac.get("count") or 0) > 0:
        count = int(pac["count"])
        ectopy.append(f"{count} suspected {'PAC' if count == 1 else 'PACs'}")
    ectopy_text = " Ectopy: " + " and ".join(ectopy) + "." if ectopy else ""
    prefix = (
        "Signal quality was not assessed. "
        if _quality_not_assessed(payload)
        else ""
    )
    if quality.get("usable") is False or str(quality.get("status") or "") == "unusable":
        return prefix + (
            "Insufficient signal for automated interpretation. No reliable rhythm or "
            "morphology conclusion can be drawn from this recording; repeat ECG is advised."
        )
    if status == "afib":
        percentage = rhythm.get("flagged_percentage_of_analyzed")
        text = "Automated screening suggests atrial fibrillation"
        if percentage is not None:
            text += f" involving approximately {_percent_text(percentage)} of the analysed recording"
        text += "."
        return prefix + text + ectopy_text
    if rhythm.get("coverage_limited"):
        coverage = rhythm.get("coverage_percentage")
        return prefix + (
            f"Automated rhythm assessment is limited: only {_percent_text(coverage)} of the "
            "recording was analysable, so atrial fibrillation cannot be excluded."
            + ectopy_text
            + " Repeat ECG with stable electrode contact is advised."
        )
    if status == "non_af":
        return prefix + (
            "No atrial fibrillation pattern was detected by the automated screen."
            + ectopy_text
            + " This does not exclude other cardiac abnormalities."
        )
    return prefix + (
        "Automated rhythm assessment was not available for this recording."
        + ectopy_text
        + " Clinical correlation is required."
    )


def _recommendations(payload: dict) -> list[str]:
    quality = (payload.get("signal") or {}).get("quality") or {}
    rhythm = payload.get("rhythm") or {}
    status = str(rhythm.get("status") or "").lower()
    recommendations: list[str] = []
    if _quality_not_assessed(payload):
        recommendations.append(
            "Repeat with signal quality assessment enabled before clinical interpretation."
        )

    if quality.get("usable") is False or rhythm.get("coverage_limited"):
        recommendations.append(
            "Repeat the ECG with stable electrode contact and a longer recording before relying on this screen."
        )
    if status == "afib":
        recommendations.append(
            "Clinical correlation; consider a 12-lead ECG and ambulatory rhythm monitoring."
        )
    if _has_ectopy(payload):
        recommendations.append(
            "Review the suspected ectopic beat burden in the clinical context."
        )
    abnormality = payload.get("abnormality") or {}
    if abnormality.get("status") == "positive" or not (abnormality.get("lead_verified") is True):
        recommendations.append(
            "Confirm lead placement and amplitude calibration; a standard 12-lead ECG is needed for morphology assessment."
        )
    if not recommendations:
        recommendations.append("Clinical correlation as indicated by the patient's presentation.")
    return recommendations[:4]


@dataclass
class _Strip:
    start: float
    end: float
    title: str


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _overlaps(start: float, end: float, region: dict) -> bool:
    try:
        region_start = float(region.get("start_seconds"))
        region_end = float(region.get("end_seconds"))
    except (TypeError, ValueError):
        return False
    return start < region_end - 1e-6 and end > region_start + 1e-6


def _ectopic_times(payload: dict) -> list[tuple[float, str]]:
    found: dict[float, str] = {}
    for beat in (payload.get("beats") or {}).get("timeline") or []:
        classification = str(beat.get("classification") or "").lower()
        if classification in {"pvc", "pac", "ambiguous"}:
            try:
                found[float(beat["seconds"])] = classification.upper()
            except (KeyError, TypeError, ValueError):
                continue
    for key in ("pvc", "pac"):
        for beat in (payload.get(key) or {}).get("beats") or []:
            try:
                found.setdefault(float(beat["seconds"]), key.upper())
            except (KeyError, TypeError, ValueError):
                continue
    return sorted(found.items())


def _strip_specs(payload: dict) -> list[_Strip]:
    recording = payload.get("recording") or {}
    signal = payload.get("signal") or {}
    duration = float(
        recording.get("duration_seconds")
        or signal.get("duration_seconds")
        or 0.0
    )
    if duration <= 0:
        return []
    if duration <= 10:
        strip_length = duration
        maximum = 1
    elif duration <= 20:
        strip_length = duration / 2
        maximum = 2
    else:
        strip_length = 10.0
        maximum = 2 if duration <= 90 else 4

    quality = signal.get("quality") or {}
    gate = quality.get("gate_applied") is not False
    excluded = (
        quality.get("excluded_regions")
        if gate
        else quality.get("diagnostic_excluded_regions")
    ) or []
    usable = quality.get("usable_regions") or []
    rhythm = payload.get("rhythm") or {}
    afib_regions = (rhythm.get("regions") or []) if rhythm.get("status") == "afib" else []
    ectopics = _ectopic_times(payload)

    abnormal: list[tuple[float, str]] = []
    for region in afib_regions:
        start = _clamp(float(region.get("start_seconds", 0)), 0, max(0, duration - strip_length))
        abnormal.append((start, "AFib-positive segment"))
    for moment, kind in ectopics:
        start = _clamp(moment - strip_length / 2, 0, max(0, duration - strip_length))
        abnormal.append((start, f"Suspected {kind} at {moment:.1f} s"))

    other: list[tuple[float, str]] = []
    for region in excluded:
        start = _clamp(float(region.get("start_seconds", 0)), 0, max(0, duration - strip_length))
        other.append((start, "Quality-classified noisy segment"))
    for region in usable:
        start = _clamp(float(region.get("start_seconds", 0)), 0, max(0, duration - strip_length))
        other.append((start, "Analysed segment"))
    if afib_regions:
        last_end = max(float(item.get("end_seconds", 0)) for item in afib_regions)
        if last_end <= duration - strip_length + 1e-6:
            start = _clamp(last_end, 0, max(0, duration - strip_length))
            other.append((start, "Post-event segment"))
    for fraction in (0.0, 0.5, 0.75, 1.0):
        start = _clamp(duration * fraction, 0, max(0, duration - strip_length))
        other.append((start, "Recorded segment"))

    chosen: list[tuple[float, str]] = []

    def distinct(start: float) -> bool:
        return all(abs(start - item[0]) >= strip_length * 0.6 for item in chosen)

    def take(source: list[tuple[float, str]]) -> None:
        for candidate in source:
            if distinct(candidate[0]):
                chosen.append(candidate)
                return

    for index in range(maximum):
        source = abnormal if index % 2 == 0 and abnormal else other
        if len(chosen) >= len(abnormal) + len(other):
            break
        before = len(chosen)
        take(source)
        if len(chosen) == before:
            take(other if source is abnormal else abnormal)
        if len(chosen) == before:
            for fraction in (0.25, 0.6, 0.9):
                candidate = (
                    _clamp(duration * fraction, 0, max(0, duration - strip_length)),
                    "Recorded segment",
                )
                if distinct(candidate[0]):
                    chosen.append(candidate)
                    break
        if len(chosen) == before:
            break

    strips: list[_Strip] = []
    for start, title in chosen:
        end = min(duration, start + strip_length)
        if (
            title in {"Recorded segment", "Post-event segment"}
            and rhythm.get("status") == "afib"
            and any(_overlaps(start, end, region) for region in afib_regions)
        ):
            title = "AFib-positive segment"
        elif title == "Recorded segment" and any(
            _overlaps(start, end, region) for region in excluded
        ):
            title = "Quality-classified noisy segment"
        strips.append(
            _Strip(start=round(start, 3), end=round(end, 3), title=title)
        )
    return strips


# --- report ---------------------------------------------------------------


class MedicalReport:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.pdf = _PDF()
        self.y = PAGE_HEIGHT - MARGIN
        self.patient = payload.get("patient") or {}
        self.session = payload.get("session") or {}
        self.signal = payload.get("signal") or {}
        self.recording = payload.get("recording") or {}
        self.duration = float(
            self.recording.get("duration_seconds")
            or self.signal.get("duration_seconds")
            or self.session.get("duration_seconds")
            or 0.0
        )
        simulation = payload.get("simulation") or {}
        self.simulated = bool(simulation)
        self.research = payload.get("analysis_mode") == "research_ungated"
        self.report_id = str(payload.get("report_id") or "Pending")
        self.recorded_at = self.session.get("start_time") or payload.get("analyzed_at")

    # -- chrome -------------------------------------------------------------

    def _draw_header(self, *, additional: bool = False) -> None:
        if additional:
            self.pdf.text(MARGIN, PAGE_HEIGHT - 40, "PulseTrace ECG", size=9.5, font="F2", color=ACCENT)
            self.pdf.text(
                MARGIN + 82,
                PAGE_HEIGHT - 40,
                "Electrocardiogram Report - additional strips",
                size=9.0,
                font="F2",
                color=INK,
            )
            self.pdf.text(
                PAGE_WIDTH - MARGIN - 120,
                PAGE_HEIGHT - 40,
                f"Report {self.report_id}",
                size=7.5,
                color=MUTED,
            )
            self.pdf.line(MARGIN, PAGE_HEIGHT - 49, PAGE_WIDTH - MARGIN, PAGE_HEIGHT - 49)
            self.y = PAGE_HEIGHT - 64
            return

        self.pdf.text(MARGIN, self.y, "PulseTrace ECG", size=10.0, font="F2", color=ACCENT)
        self.pdf.text(MARGIN, self.y - 22, "Electrocardiogram Report", size=18.0, font="F2", color=INK)
        self.pdf.text(
            PAGE_WIDTH - MARGIN - 130,
            self.y - 1,
            f"Report ID  {self.report_id}",
            size=7.5,
            color=MUTED,
        )
        self.pdf.text(
            PAGE_WIDTH - MARGIN - 170,
            self.y - 13,
            f"Recorded  {_format_datetime(self.recorded_at)}",
            size=7.5,
            color=MUTED,
        )
        self.y -= 34
        self.pdf.line(MARGIN, self.y, PAGE_WIDTH - MARGIN, self.y)
        self.y -= 12

        tags: list[str] = []
        if self.simulated:
            tags.append("SIMULATED RECORDING - NOT A PATIENT ECG")
        if self.research:
            tags.append(
                "EXPERIMENTAL MODE - SIGNAL QUALITY ASSESSMENT DISABLED - "
                "NOT FOR CLINICAL INTERPRETATION"
            )
        if tags:
            self.pdf.text(MARGIN, self.y, "  |  ".join(tags), size=7.0, font="F2", color=WARN)
            self.y -= 12

    def _draw_footer(self, page_total: int) -> None:
        for index, page in enumerate(self.pdf.pages):
            page.content.append(
                f"q {_color(RULE)} RG 0.6 w {_num(MARGIN)} 66 m "
                f"{_num(PAGE_WIDTH - MARGIN)} 66 l S Q"
            )
            page.content.append(
                f"BT /F1 7 Tf {_color(INK)} rg 1 0 0 1 {_num(MARGIN)} 48 Tm "
                "(Physician signature: ______________________________    Date: ______________) Tj ET"
            )
            page.content.append(
                f"BT /F1 6.4 Tf {_color(MUTED)} rg 1 0 0 1 {_num(MARGIN)} 34 Tm "
                "(Electronically generated by PulseTrace ECG. Automated screening aid; not a medical diagnosis. Clinical correlation required.) Tj ET"
            )
            page.content.append(
                f"BT /F1 6.4 Tf {_color(MUTED)} rg 1 0 0 1 {_num(PAGE_WIDTH - MARGIN - 46)} 34 Tm "
                f"(Page {index + 1} of {page_total}) Tj ET"
            )
            tags: list[str] = []
            if self.simulated:
                tags.append("SIMULATED RECORDING")
            if self.research:
                tags.append(
                    "EXPERIMENTAL - SIGNAL QUALITY ASSESSMENT DISABLED - "
                    "NOT FOR CLINICAL INTERPRETATION"
                )
            if tags:
                page.content.append(
                    f"BT /F1 6.4 Tf {_color(WARN)} rg 1 0 0 1 {_num(MARGIN)} 22 Tm "
                    f"({' | '.join(tags)} - not for clinical decision-making) Tj ET"
                )

    # -- layout -------------------------------------------------------------

    def section(self, title: str) -> None:
        self.y -= 8
        self.pdf.text(MARGIN, self.y, title.upper(), size=7.2, font="F2", color=ACCENT)
        self.y -= 6
        self.pdf.line(MARGIN, self.y, PAGE_WIDTH - MARGIN, self.y, color=(0.90, 0.94, 0.94), width=0.5)
        self.y -= 10

    def paragraph(self, text: str, *, size: float = 8.2, leading: float = 10.8) -> None:
        for line in _wrap(text, max(20, int(CONTENT_WIDTH / (size * 0.50)))):
            self.pdf.text(MARGIN, self.y, line, size=size, color=INK)
            self.y -= leading
        self.y -= 3

    def label_value_table(
        self,
        items: list[tuple[str, str]],
        *,
        columns: int = 3,
        row_height: float = 27,
        value_size: float = 8.0,
    ) -> None:
        rows = max(1, math.ceil(len(items) / columns))
        height = rows * row_height
        top = self.y
        self.pdf.rect(MARGIN, top - height, CONTENT_WIDTH, height, fill=LIGHT, stroke=(0.91, 0.94, 0.94))
        column_width = CONTENT_WIDTH / columns
        for index, (label, value) in enumerate(items):
            row = index // columns
            column = index % columns
            x = MARGIN + column * column_width + 7
            row_top = top - row * row_height
            self.pdf.text(x, row_top - 8, label, size=6.0, color=MUTED)
            max_chars = max(12, int((column_width - 12) / (value_size * 0.50)))
            lines = _wrap(str(value), max_chars)[:2]
            self.pdf.text(x, row_top - 18, lines[0], size=value_size, font="F2", color=INK)
            if len(lines) > 1:
                self.pdf.text(x, row_top - 26, lines[1], size=value_size, font="F2", color=INK)
        self.y = top - height - 5

    def findings_table(self, rows: list[tuple[str, str]]) -> None:
        label_width = 108
        text_width = CONTENT_WIDTH - label_width - 14
        size = 7.4
        leading = 9.2
        prepared: list[tuple[str, list[str]]] = []
        height = 0.0
        for label, value in rows:
            lines = _wrap(value, max(20, int(text_width / (size * 0.50))))
            prepared.append((label, lines))
            height += max(18.0, len(lines) * leading + 7)
        self.pdf.rect(MARGIN, self.y - height, CONTENT_WIDTH, height, fill=SOFT, stroke=(0.91, 0.94, 0.94))
        top = self.y
        for label, lines in prepared:
            row_height = max(18.0, len(lines) * leading + 7)
            self.pdf.text(MARGIN + 7, top - 11, label, size=6.2, font="F2", color=MUTED)
            y = top - 11
            for line in lines:
                self.pdf.text(MARGIN + label_width, y, line, size=size, color=INK)
                y -= leading
            top -= row_height
            self.pdf.line(
                MARGIN + 5,
                top,
                PAGE_WIDTH - MARGIN - 5,
                top,
                color=(0.91, 0.94, 0.94),
                width=0.4,
            )
        self.y -= height + 6

    # -- waveform -----------------------------------------------------------

    def ecg_strip(
        self,
        strip: _Strip,
        *,
        height: float,
        samples: list[float],
        total_duration: float,
        ectopics: list[tuple[float, str]],
        amplitude_unit: str,
    ) -> None:
        start, end = strip.start, strip.end
        duration = max(0.1, end - start)
        self.pdf.text(MARGIN, self.y, f"{strip.title}  ·  {start:.1f}-{end:.1f} s", size=7.2, font="F2", color=INK)
        self.pdf.text(
            PAGE_WIDTH - MARGIN - 120,
            self.y,
            f"Time {duration:.1f} s / strip",
            size=6.4,
            color=MUTED,
        )
        self.y -= 9
        top = self.y
        bottom = top - height
        self.pdf.rect(MARGIN, bottom, CONTENT_WIDTH, height, fill=(1.0, 1.0, 1.0), stroke=(0.80, 0.86, 0.86))

        # Conventional ECG-paper style grid: 0.2 s minor / 1 s major.
        minor_steps = max(1, int(round(duration / 0.2)))
        for step in range(1, minor_steps):
            x = MARGIN + CONTENT_WIDTH * step / minor_steps
            colour = GRID_MAJOR if step % 5 == 0 else GRID_MINOR
            self.pdf.line(x, bottom, x, top, color=colour, width=0.35 if step % 5 else 0.5)
        for step in range(1, 10):
            y = bottom + height * step / 10
            colour = GRID_MAJOR if step % 5 == 0 else GRID_MINOR
            self.pdf.line(MARGIN, y, PAGE_WIDTH - MARGIN, y, color=colour, width=0.35 if step % 5 else 0.5)

        if samples:
            total_samples = len(samples)
            first = int(round(start / max(total_duration, 1e-9) * (total_samples - 1)))
            last = int(round(end / max(total_duration, 1e-9) * (total_samples - 1)))
            first = max(0, min(total_samples - 1, first))
            last = max(first + 1, min(total_samples, last))
            values = [float(item) for item in samples[first:last]]
            if values:
                ordered = sorted(values)
                low = ordered[max(0, int(0.01 * (len(ordered) - 1)))]
                high = ordered[min(len(ordered) - 1, int(0.99 * (len(ordered) - 1)))]
                span = max(0.30, high - low)
                midpoint = (high + low) / 2
                stride = max(1, len(values) // 1300)
                points: list[tuple[float, float]] = []
                for index, value in enumerate(values[::stride]):
                    x = MARGIN + (index / max(1, len(values[::stride]) - 1)) * CONTENT_WIDTH
                    y = bottom + height / 2 + ((value - midpoint) / span) * (height * 0.75)
                    y = min(top - 3, max(bottom + 3, y))
                    points.append((x, y))
                self.pdf.polyline(points, color=TRACE, width=0.85)
                unit = amplitude_unit or "units"
                self.pdf.text(
                    PAGE_WIDTH - MARGIN - 100,
                    top - 8,
                    f"Display scale {span:.2f} {unit}",
                    size=6.0,
                    color=MUTED,
                )

        # Ectopic markers: small ticks below the trace, labelled only when few.
        in_strip = [(moment, kind) for moment, kind in ectopics if start <= moment <= end]
        for index, (moment, kind) in enumerate(in_strip[:10]):
            x = MARGIN + ((moment - start) / duration) * CONTENT_WIDTH
            self.pdf.line(x, bottom + 3, x, bottom + 8, color=WARN, width=0.7)
            self.pdf.circle(x, bottom + 9.5, 1.2, fill=WARN)
            if index < 3:
                self.pdf.text(x + 2, bottom + 6, kind[:3], size=5.2, color=WARN)

        self.pdf.text(MARGIN + 4, bottom + 3, f"{start:.1f} s", size=5.8, color=MUTED)
        self.pdf.text(MARGIN + CONTENT_WIDTH - 26, bottom + 3, f"{end:.1f} s", size=5.8, color=MUTED)

        self.y = bottom - 7

    # -- content ------------------------------------------------------------

    def render(self) -> None:
        self._draw_header()
        self._patient_section()
        self._measurement_section()
        strips = _strip_specs(self.payload)
        self._waveform_section(strips[:2], height=78.0)
        self._findings_section()
        self.section("Impression")
        self.paragraph(_impression(self.payload), size=8.4, leading=11.0)
        self.section("Recommendations")
        for recommendation in _recommendations(self.payload):
            self.paragraph(f"- {recommendation}", size=8.0, leading=10.4)

        @dataclass
        class _Extra:
            strips: list[_Strip]

        extra = _Extra(strips=strips[2:])
        if extra.strips:
            self.pdf.new_page()
            self._draw_header(additional=True)
            self.section("Additional ECG strips")
            self.paragraph(
                "Additional representative strips from the same recording. Display scales are shown; "
                "formal amplitude calibration is not verified.",
                size=7.4,
                leading=9.6,
            )
            abnormality = self.payload.get("abnormality") or {}
            amplitude = abnormality.get("amplitude") or {}
            self._draw_strips(
                extra.strips,
                height=300.0,
                samples=[float(item) for item in self.payload.get("waveform_samples") or []],
                amplitude_unit="mV" if amplitude.get("calibrated") is True else "units",
            )

    def _patient_section(self) -> None:
        patient = self.patient
        self.section("Patient information")
        self.label_value_table(
            [
                ("Patient name", str(patient.get("full_name") or "Not recorded")),
                ("Patient ID", str(patient.get("patient_id") or "Not recorded")),
                ("Age / sex", _age_sex(patient)),
                ("Recording duration", _duration_text(self.duration)),
                ("Recording type", _recording_type(self.payload)),
                ("Lead / calibration", f"{_lead_text(self.payload)}; amplitude calibration unverified"),
            ],
            columns=3,
            row_height=32,
        )

    def _measurement_section(self) -> None:
        measurements = self.payload.get("measurements") or {}
        hr = _num_text(measurements.get("heart_rate_bpm"), 0, " bpm")
        hr_min = measurements.get("heart_rate_min_bpm")
        hr_max = measurements.get("heart_rate_max_bpm")
        if hr_min is not None or hr_max is not None:
            hr_range = f"{_num_text(hr_min, 0, '', '-')} - {_num_text(hr_max, 0, ' bpm', '-')}"
        else:
            hr_range = "Not available"
        rr = _num_text(measurements.get("rr_mean_ms"), 0, " ms")
        beats = measurements.get("beats_analyzed")
        if beats is None:
            beats = (self.payload.get("beats") or {}).get("analyzed_beats")
        quality = _quality_label(self.payload)
        self.section("ECG measurements")
        self.label_value_table(
            [
                ("Heart rate", hr),
                ("Heart-rate range", hr_range),
                ("RR interval", rr),
                ("Analysed beats", str(int(beats)) if beats is not None else "Not available"),
                ("Signal quality", quality),
            ],
            columns=5,
            row_height=32,
            value_size=7.8,
        )
        if _quality_not_assessed(self.payload):
            self.pdf.text(
                MARGIN,
                self.y,
                f"Analysis coverage: {_duration_text(self.duration)} of the complete "
                "recording (100%). Signal quality was not assessed.",
                size=6.4,
                color=MUTED,
            )
            self.y -= 11

    def _waveform_section(self, strips: list[_Strip], *, height: float) -> None:
        self.section("ECG waveform")
        samples = [float(item) for item in self.payload.get("waveform_samples") or []]
        if not strips or not samples:
            self.paragraph(
                "No stored ECG strip is available for this recording. Measurements and automated "
                "findings above are based on the stored signal; a waveform review is not possible.",
                size=7.8,
            )
            return
        abnormality = self.payload.get("abnormality") or {}
        amplitude = abnormality.get("amplitude") or {}
        unit = "mV" if amplitude.get("calibrated") is True else "units"
        self._draw_strips(
            strips,
            height=height,
            samples=samples,
            amplitude_unit=unit,
        )
        self.pdf.text(
            MARGIN,
            self.y,
            "Display scales only; formal amplitude calibration is not verified. "
            "Suspected ectopic beats are marked below the trace.",
            size=6.0,
            color=MUTED,
        )
        self.y -= 10

    def _draw_strips(
        self,
        strips: list[_Strip],
        *,
        height: float,
        samples: list[float] | None = None,
        amplitude_unit: str = "units",
    ) -> None:
        samples = samples if samples is not None else [float(item) for item in self.payload.get("waveform_samples") or []]
        ectopics = _ectopic_times(self.payload)
        for strip in strips:
            self.ecg_strip(
                strip,
                height=height,
                samples=samples,
                total_duration=self.duration,
                ectopics=ectopics,
                amplitude_unit=amplitude_unit,
            )

    def _findings_section(self) -> None:
        afib, duration = _afib_assessment(self.payload)
        pvc = _beat_text(self.payload.get("pvc") or {})
        pac = _beat_text(self.payload.get("pac") or {})
        morphology = _morphology_text(self.payload)
        self.section("Automated findings")
        self.findings_table(
            [
                ("Atrial fibrillation", afib),
                ("Estimated AFib duration", duration),
                ("Suspected PVCs", pvc),
                ("Suspected PACs", pac),
                ("Morphology", morphology),
            ]
        )
        self.pdf.text(
            MARGIN,
            self.y,
            "Automated screening findings are not confirmed diagnoses.",
            size=6.3,
            color=MUTED,
        )
        self.y -= 10

    def build(self) -> bytes:
        self._draw_footer(len(self.pdf.pages))
        return self.pdf.build(
            title=f"Electrocardiogram report {self.report_id}",
            author="PulseTrace ECG",
        )


def render_report(payload: dict) -> bytes:
    """Render the physician-facing ECG report for a stored analysis."""

    report = MedicalReport(payload)
    report.render()
    return report.build()


__all__ = ["render_report"]
