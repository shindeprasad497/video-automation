"""Shared visual theme palettes and story layouts so every video looks distinct by topic."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThemeSpec:
    id: str
    bg: str
    panel: str
    primary: str
    secondary: str
    text_accent: str
    orb_a: str
    orb_b: str
    pattern: str  # grid | dots | diagonal | rings
    badge_fg: str = "#0B0E14"


THEMES: dict[str, ThemeSpec] = {
    "java_amber": ThemeSpec(
        id="java_amber",
        bg="#0D1117",
        panel="#161B22",
        primary="#F59E0B",
        secondary="#FB923C",
        text_accent="#FDE68A",
        orb_a="rgba(245, 158, 11, 0.26)",
        orb_b="rgba(251, 146, 60, 0.20)",
        pattern="grid",
    ),
    "spring_emerald": ThemeSpec(
        id="spring_emerald",
        bg="#061411",
        panel="#0E211C",
        primary="#10B981",
        secondary="#34D399",
        text_accent="#A7F3D0",
        orb_a="rgba(16, 185, 129, 0.26)",
        orb_b="rgba(52, 211, 153, 0.18)",
        pattern="dots",
    ),
    "ai_neon": ThemeSpec(
        id="ai_neon",
        bg="#0A0818",
        panel="#14112B",
        primary="#A78BFA",
        secondary="#22D3EE",
        text_accent="#DDD6FE",
        orb_a="rgba(167, 139, 250, 0.28)",
        orb_b="rgba(34, 211, 238, 0.22)",
        pattern="rings",
    ),
    "system_blue": ThemeSpec(
        id="system_blue",
        bg="#060D1A",
        panel="#0E192E",
        primary="#38BDF8",
        secondary="#818CF8",
        text_accent="#BAE6FD",
        orb_a="rgba(56, 189, 248, 0.26)",
        orb_b="rgba(129, 140, 248, 0.20)",
        pattern="grid",
    ),
    "security_rose": ThemeSpec(
        id="security_rose",
        bg="#14080D",
        panel="#231018",
        primary="#FB7185",
        secondary="#FBBF24",
        text_accent="#FECDD3",
        orb_a="rgba(251, 113, 133, 0.28)",
        orb_b="rgba(251, 191, 36, 0.18)",
        pattern="diagonal",
    ),
    "cloud_teal": ThemeSpec(
        id="cloud_teal",
        bg="#061216",
        panel="#0F2229",
        primary="#2DD4BF",
        secondary="#F59E0B",
        text_accent="#99F6E4",
        orb_a="rgba(45, 212, 191, 0.24)",
        orb_b="rgba(245, 158, 11, 0.18)",
        pattern="dots",
    ),
    "dsa_indigo": ThemeSpec(
        id="dsa_indigo",
        bg="#0B0B19",
        panel="#15162C",
        primary="#818CF8",
        secondary="#A3E635",
        text_accent="#C7D2FE",
        orb_a="rgba(129, 140, 248, 0.26)",
        orb_b="rgba(163, 230, 53, 0.18)",
        pattern="diagonal",
    ),
    "career_gold": ThemeSpec(
        id="career_gold",
        bg="#120E08",
        panel="#211A10",
        primary="#FBBF24",
        secondary="#FDE68A",
        text_accent="#FEF3C7",
        orb_a="rgba(251, 191, 36, 0.24)",
        orb_b="rgba(253, 230, 138, 0.16)",
        pattern="rings",
    ),
}


def pick_default_theme(source_file: str) -> str:
    low = source_file.lower()
    if low.startswith("ai-engineering/") or "spring_ai" in low or "agentic" in low:
        return "ai_neon"
    if low.startswith(("spring-ecosystem/", "spring-boot-4/")):
        return "spring_emerald"
    if "spot_the_bug" in low or "security" in low or "owasp" in low or "incident" in low:
        return "security_rose"
    if low.startswith(("system-design/", "distributed-systems/", "databases-caching/")):
        return "system_blue"
    if low.startswith(("cloud-aws/", "devops-security/", "networking-os/")):
        return "cloud_teal"
    if low.startswith("dsa/"):
        return "dsa_indigo"
    if low.startswith(("behavioral-star/", "design-patterns/")):
        return "career_gold"
    return "java_amber"


def get_theme(theme_id: str | None, source_file: str = "") -> ThemeSpec:
    if theme_id and theme_id in THEMES:
        return THEMES[theme_id]
    return THEMES[pick_default_theme(source_file)]


def pattern_css(pattern: str) -> str:
    if pattern == "dots":
        return (
            "background-image: radial-gradient(rgba(255,255,255,0.065) 1.5px, transparent 1.5px);"
            "background-size: 40px 40px;"
        )
    if pattern == "diagonal":
        return (
            "background-image: repeating-linear-gradient(-45deg, "
            "rgba(255,255,255,0.028) 0px, rgba(255,255,255,0.028) 2px, "
            "transparent 2px, transparent 28px);"
        )
    if pattern == "rings":
        return (
            "background-image: radial-gradient(circle at 50% 42%, "
            "transparent 180px, rgba(255,255,255,0.035) 182px, transparent 184px, "
            "transparent 340px, rgba(255,255,255,0.03) 342px, transparent 344px, "
            "transparent 500px, rgba(255,255,255,0.025) 502px, transparent 504px);"
        )
    return (
        "background-image: "
        "linear-gradient(rgba(255,255,255,0.032) 1px, transparent 1px), "
        "linear-gradient(90deg, rgba(255,255,255,0.032) 1px, transparent 1px);"
        "background-size: 64px 64px;"
    )


# Ordered stage keys per story layout
LAYOUT_STAGE_ORDERS: dict[str, list[str]] = {
    "standard_explainer": ["HOOK", "CORE CONCEPT", "CODE EXAMPLE", "PRO TIP", "FOLLOW"],
    "bug_hunt": ["CODE EXAMPLE", "QUICK QUIZ", "PRO TIP", "CORE CONCEPT", "FOLLOW"],
    "vs_battle": ["HOOK", "PRO TIP", "CORE CONCEPT", "CODE EXAMPLE", "FOLLOW"],
    "architecture_flow": ["HOOK", "CORE CONCEPT", "PRO TIP", "CODE EXAMPLE", "FOLLOW"],
    "star_story": ["HOOK", "TIMELINE", "PRO TIP", "FOLLOW"],
    "quiz_challenge": ["HOOK", "QUICK QUIZ", "CODE EXAMPLE", "CORE CONCEPT", "PRO TIP", "FOLLOW"],
    "concept_only": ["HOOK", "CORE CONCEPT", "PRO TIP", "FOLLOW"],
}
