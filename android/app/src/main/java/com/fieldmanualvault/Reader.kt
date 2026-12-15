package com.fieldmanualvault

/** "TC 3-21.76 (2025) - 02 Preface" → overline "TC 3-21.76 · 2025 · Ch 2", title "Preface". */
data class Label(val overline: String?, val title: String)

private val DESIGNATION = Regex("""^(.+?) \((\d{4}|Undated)\)(?: - (\d+))? (.+)$""")
private val OVERVIEW = Regex("""^(\S+(?: \S+){0,2}?) — (.+)$""")

/** Also "FM 4-25.11 — First Aid" (a manual's overview page) → overline "FM 4-25.11", title "First Aid". */
fun label(title: String): Label {
    val m = DESIGNATION.matchEntire(title.trim())
        ?: return OVERVIEW.matchEntire(title.trim())?.destructured?.let { (d, t) -> Label(d, t) } ?: Label(null, title)
    val (des, year, ch, rest) = m.destructured
    val over = listOfNotNull(
        des,
        year.takeIf { it != "Undated" },
        ch.toIntOrNull()?.let { "Ch $it" },
    ).joinToString(" · ")
    return Label(over, rest)
}

private fun hex(c: Long) = "#%06X".format(c and 0xFFFFFF)

/**
 * Replaces the archive's own stylesheet, so pages match the app (and its dark mode) without
 * rebuilding the ZIM.
 */
fun readerCss(dark: Boolean, red: Boolean = false): String {
    // red mode draws in grays; the WebView's color filter then turns brightness into red
    val c = when {
        red -> longArrayOf(0x000000, 0x141414, 0x2E2E2E, 0xD8D8D8, 0x8A8A8A, 0xFFFFFF)
        dark -> Palette.Dark.run { longArrayOf(BG, CARD, LINE, FG, MUTED, ACCENT) }
        else -> Palette.Light.run { longArrayOf(BG, CARD, LINE, FG, MUTED, ACCENT) }
    }
    val (bg, card, line, fg, muted) = c
    val accent = c[5]
    return """
:root{--bg:${hex(bg)};--card:${hex(card)};--line:${hex(line)};--fg:${hex(fg)};--muted:${hex(muted)};--accent:${hex(accent)};color-scheme:${if (dark) "dark" else "light"}}
html{-webkit-text-size-adjust:100%;background:var(--bg)}
body{font:17px/1.62 Roboto,system-ui,sans-serif;max-width:44em;margin:0 auto;padding:6px 20px 72px;color:var(--fg);background:var(--bg);overflow-wrap:break-word;-webkit-tap-highlight-color:transparent}
h1{font-size:1.7em;line-height:1.2;font-weight:700;letter-spacing:-.015em;margin:.5em 0 .6em}
h2{font-size:1.28em;line-height:1.3;font-weight:650;margin:1.9em 0 .5em;padding-top:.9em;border-top:1px solid var(--line)}
h3{font-size:1.08em;font-weight:650;margin:1.5em 0 .4em}h4,h5,h6{font-size:1em;font-weight:650;margin:1.3em 0 .3em;color:var(--muted)}
p{margin:.75em 0}ul,ol{padding-left:1.3em}li{margin:.3em 0}li::marker{color:var(--muted)}
a{color:var(--accent);text-decoration:none;font-weight:500}strong{font-weight:650}
::selection{background:${hex(accent)}44}
img{max-width:100%;height:auto;display:block;margin:16px auto;border-radius:12px;background:#fff}
hr{border:0;border-top:1px solid var(--line);margin:2em 0}
code{font:.88em ui-monospace,monospace;background:var(--card);border:1px solid var(--line);padding:1px 5px;border-radius:6px}
table{display:block;overflow-x:auto;border-collapse:separate;border-spacing:0;font-size:.88em;line-height:1.45;margin:1.2em 0;border:1px solid var(--line);border-radius:12px}
th,td{padding:8px 11px;vertical-align:top;border-bottom:1px solid var(--line);text-align:left}
th{background:var(--card);font-weight:650}tr:last-child td{border-bottom:0}
blockquote{margin:1.3em 0;padding:.9em 1.1em;background:var(--card);border:1px solid var(--line);border-left:3px solid var(--accent);border-radius:4px 12px 12px 4px}
blockquote{font-size:.94em;line-height:1.55}blockquote p{margin:.35em 0}blockquote>:first-child{margin-top:0}blockquote>:last-child{margin-bottom:0}blockquote.warning{border-left-color:#D9544A}blockquote.tip{border-left-color:#4FA36B}blockquote.abstract{border-left-color:#5B8BD6}
p.nav{display:flex;flex-wrap:wrap;gap:8px;font-size:0;margin:14px 0 20px}
p.nav a{font-size:14px;font-weight:600;padding:7px 14px;border-radius:999px;background:var(--card);border:1px solid var(--line);color:var(--fg)}
p.nav a:first-child{color:var(--accent)}
body.home h1{font-size:2.1em;margin:.7em 0 .2em}
body.home h1+p{color:var(--muted);font-size:.95em;margin-bottom:1.6em}
body.home h2{border-top:0;padding-top:0;font-size:.78em;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}
body.home ul{list-style:none;padding:0}
body.home li{margin:8px 0;padding:12px 15px;background:var(--card);border:1px solid var(--line);border-radius:14px;font-size:.92em;color:var(--muted);line-height:1.4}
body.home li a{display:block;font-size:1.05em;margin-bottom:2px}
/* overview: the facts line under the title becomes chips */
body:not(.home)>h1:first-child+p{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:.86em;color:var(--muted);margin:-.2em 0 1.4em}
body:not(.home)>h1:first-child+p a,body:not(.home)>h1:first-child+p strong{padding:4px 11px;border-radius:999px;background:var(--card);border:1px solid var(--line);font-weight:600}
body:not(.home)>h1:first-child+p strong{color:var(--fg)}
/* contents, references, cited-by: clean rows instead of bullets */
h2#contents+ul,h2#references~ul,h2#cited-by~ul{list-style:none;padding:0;margin:.4em 0 1.2em;border-top:1px solid var(--line)}
h2#contents+ul>li{margin:0;padding:12px 2px;border-bottom:1px solid var(--line)}
h2#contents+ul>li>a{display:block;color:var(--fg);font-weight:600}
h2#contents+ul>li>a::after{content:"›";float:right;color:var(--muted);font-weight:400;margin-left:8px}
h2#contents+ul ul{list-style:none;margin:6px 0 0;padding:0 0 0 12px;border-left:2px solid var(--line)}
h2#contents+ul ul li{margin:0;padding:4px 0;font-size:.84em;line-height:1.35}
h2#contents+ul ul a{color:var(--muted);font-weight:500}
h2#references~ul>li,h2#cited-by~ul>li{margin:0;padding:10px 2px;border-bottom:1px solid var(--line);font-size:.92em;line-height:1.4;color:var(--muted)}
h2#references~ul a,h2#cited-by~ul a{display:block;font-size:1.04em}
h2#references+p,h2#cited-by+p{font-size:.86em;color:var(--muted)}
/* chapter: prev/next at the bottom and source links as buttons */
body>hr+p:last-child{display:flex;flex-wrap:wrap;gap:8px;font-size:0;margin:20px 0}
body>hr+p:last-child a{font-size:14px;font-weight:600;padding:9px 16px;border-radius:999px;background:var(--card);border:1px solid var(--line);color:var(--fg)}
body>hr+p:last-child a:last-child{background:var(--accent);border-color:var(--accent);color:var(--bg);margin-left:auto}
""" + if (red) "img{filter:invert(1);background:#fff;opacity:.85}\n" else ""
}

private val OBSIDIAN_TIPS = Regex("""<blockquote class="tip">.*?</blockquote>""", RegexOption.DOT_MATCHES_ALL)

/** The home note was written for Obsidian: drop its keyboard-shortcut tips and mark it for styling. */
fun appHome(html: String): String =
    OBSIDIAN_TIPS.replaceFirst(html, "").replaceFirst("<body>", "<body class=\"home\">")
        .replace("</a> — ", "</a>")  // the link is its own line on a card, so the dash is noise
