package com.fieldmanualvault

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Reading theme; RED keeps night vision (red on black, nothing bright). */
enum class Look(val label: String) { SYSTEM("Auto"), LIGHT("Light"), DARK("Dark"), RED("Red") }

@Composable
fun Look.isDark() = when (this) {
    Look.SYSTEM -> isSystemInDarkTheme()
    Look.LIGHT -> false
    Look.DARK, Look.RED -> true
}

/** Fixed brand palette (olive and brass on graphite) instead of wallpaper colors. Shared with [readerCss]. */
object Palette {
    object Dark {
        const val BG = 0xFF0F110F
        const val CARD = 0xFF1A1D19
        const val RAISED = 0xFF242822
        const val LINE = 0xFF33382F
        const val FG = 0xFFE9E7DF
        const val MUTED = 0xFF9EA294
        const val ACCENT = 0xFFD1B979
        const val OLIVE = 0xFFA4B06A
    }

    object Light {
        const val BG = 0xFFF7F5EF
        const val CARD = 0xFFFFFFFF
        const val RAISED = 0xFFECE9E0
        const val LINE = 0xFFDEDACD
        const val FG = 0xFF1B1C18
        const val MUTED = 0xFF63665A
        const val ACCENT = 0xFF56602A
        const val OLIVE = 0xFF4B5320
    }

    /** Night vision: dim reds on black only. */
    object Red {
        const val BG = 0xFF000000
        const val CARD = 0xFF110202
        const val RAISED = 0xFF1A0404
        const val LINE = 0xFF360A08
        const val FG = 0xFFC7362B
        const val MUTED = 0xFF8C2A22
        const val ACCENT = 0xFFE5483A
    }
}

private val darkColors = with(Palette.Dark) {
    darkColorScheme(
        primary = Color(ACCENT), onPrimary = Color(0xFF221C0B),
        primaryContainer = Color(0xFF3A3420), onPrimaryContainer = Color(ACCENT),
        secondary = Color(OLIVE), onSecondary = Color(0xFF1B200A),
        secondaryContainer = Color(0xFF3A3420), onSecondaryContainer = Color(ACCENT),
        background = Color(BG), onBackground = Color(FG),
        surface = Color(BG), onSurface = Color(FG),
        surfaceVariant = Color(RAISED), onSurfaceVariant = Color(MUTED),
        surfaceContainer = Color(CARD), surfaceContainerHigh = Color(RAISED),
        surfaceContainerHighest = Color(RAISED), surfaceContainerLow = Color(CARD),
        outline = Color(LINE), outlineVariant = Color(LINE),
    )
}

private val lightColors = with(Palette.Light) {
    lightColorScheme(
        primary = Color(ACCENT), onPrimary = Color.White,
        primaryContainer = Color(0xFFE3E6C8), onPrimaryContainer = Color(0xFF2A300C),
        secondary = Color(0xFF8A6D2E), onSecondary = Color.White,
        secondaryContainer = Color(0xFFE3E6C8), onSecondaryContainer = Color(0xFF2A300C),
        background = Color(BG), onBackground = Color(FG),
        surface = Color(BG), onSurface = Color(FG),
        surfaceVariant = Color(RAISED), onSurfaceVariant = Color(MUTED),
        surfaceContainer = Color(CARD), surfaceContainerHigh = Color(RAISED),
        surfaceContainerHighest = Color(RAISED), surfaceContainerLow = Color(CARD),
        outline = Color(LINE), outlineVariant = Color(LINE),
    )
}

private val redColors = with(Palette.Red) {
    darkColorScheme(
        primary = Color(ACCENT), onPrimary = Color(BG),
        primaryContainer = Color(0xFF2A0705), onPrimaryContainer = Color(ACCENT),
        secondary = Color(MUTED), onSecondary = Color(BG),
        secondaryContainer = Color(0xFF2A0705), onSecondaryContainer = Color(ACCENT),
        background = Color(BG), onBackground = Color(FG),
        surface = Color(BG), onSurface = Color(FG),
        surfaceVariant = Color(RAISED), onSurfaceVariant = Color(MUTED),
        surfaceContainer = Color(CARD), surfaceContainerHigh = Color(RAISED),
        surfaceContainerHighest = Color(RAISED), surfaceContainerLow = Color(CARD),
        outline = Color(LINE), outlineVariant = Color(LINE),
        error = Color(ACCENT),
    )
}

private val type = Typography().run {
    copy(
        headlineMedium = headlineMedium.copy(fontWeight = FontWeight.Bold, letterSpacing = (-0.5).sp),
        titleMedium = titleMedium.copy(fontWeight = FontWeight.SemiBold, letterSpacing = 0.sp),
        labelSmall = TextStyle(fontSize = 11.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 0.8.sp),
    )
}

private val shapes = Shapes(
    small = RoundedCornerShape(10.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(24.dp),
)

@Composable
fun VaultTheme(look: Look = Look.SYSTEM, content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = when {
            look == Look.RED -> redColors
            look.isDark() -> darkColors
            else -> lightColors
        },
        typography = type,
        shapes = shapes,
        content = content,
    )
}
