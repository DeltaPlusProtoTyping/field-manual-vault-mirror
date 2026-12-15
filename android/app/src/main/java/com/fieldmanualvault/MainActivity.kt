package com.fieldmanualvault

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.animation.Crossfade
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.fromHtml
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import java.io.ByteArrayInputStream

/** Pages are served to the WebView from the archive under this made-up origin. */
private const val HOST = "vault.zim"
const val ORIGIN = "https://$HOST/"

fun urlFor(path: String) = ORIGIN + Uri.encode(path, "/")

class MainActivity : ComponentActivity() {
    private val model: VaultModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) openFrom(intent)
        setContent {
            VaultTheme {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { VaultScreen(model) }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openFrom(intent)
    }

    /** "Open with" from a file manager. */
    private fun openFrom(intent: Intent) {
        if (intent.action == Intent.ACTION_VIEW) intent.data?.let { model.open(it) }
    }
}

@Composable
fun VaultScreen(model: VaultModel) {
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        uri?.let { model.open(it) }
    }
    val pick = { picker.launch(arrayOf("application/octet-stream", "application/x-zim", "*/*")) }

    Box(Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding()) {
        // no Crossfade here: an alpha layer over the WebView stops Compose drawing the search bar
        val zim = model.zim
        if (zim == null) Welcome(model.error, model.loading, pick)
        else key(zim) { Reader(model, zim, pick) }
    }
}

@Composable
private fun Welcome(error: String?, loading: Boolean, pick: () -> Unit) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Image(painterResource(R.drawable.ic_mark), null, Modifier.size(88.dp))
        Spacer(Modifier.height(24.dp))
        Text("Field Manual Vault", style = MaterialTheme.typography.headlineMedium)
        Spacer(Modifier.height(8.dp))
        if (loading) {
            Spacer(Modifier.height(16.dp))
            CircularProgressIndicator(Modifier.size(28.dp), strokeWidth = 3.dp)
            Spacer(Modifier.height(12.dp))
            Text("Opening archive…", color = MaterialTheme.colorScheme.onSurfaceVariant)
            return@Column
        }
        Text(
            "Thousands of military manuals, fully offline. Open the FieldManualVault .zim file " +
                "on this phone or its SD card to begin.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center,
        )
        Spacer(Modifier.height(28.dp))
        Button(onClick = pick, contentPadding = PaddingValues(horizontal = 28.dp, vertical = 14.dp)) {
            Text("Open ZIM file")
        }
        error?.let {
            Spacer(Modifier.height(16.dp))
            Text(it, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center)
        }
    }
}

@Composable
private fun Reader(model: VaultModel, zim: Zim, pick: () -> Unit) {
    var web by remember { mutableStateOf<WebView?>(null) }
    var searchFocused by remember { mutableStateOf(false) }
    var page by remember { mutableStateOf(Label(null, zim.title)) }
    var progress by remember { mutableIntStateOf(100) }
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    val searching = searchFocused || model.query.isNotEmpty()
    val home = urlFor(zim.mainPath)

    fun closeSearch() {
        model.clearSearch()
        focus.clearFocus()
        keyboard?.hide()
    }

    fun go(url: String) {
        web?.loadUrl(url)
        closeSearch()
    }

    val activity = LocalContext.current as ComponentActivity
    BackHandler {
        val w = web
        when {
            searching -> closeSearch()
            w != null && w.canGoBack() -> w.goBack()
            else -> activity.finish()
        }
    }

    Column(Modifier.fillMaxSize()) {
        SearchBar(
            model, page, searching,
            onFocus = { searchFocused = it },
            onLeading = { if (searching) closeSearch() else go(home) },
            onOpen = pick,
        )
        Box(Modifier.fillMaxWidth().height(2.dp)) {
            if (progress < 100) {
                LinearProgressIndicator(
                    progress = { progress / 100f },
                    modifier = Modifier.fillMaxSize(),
                    trackColor = MaterialTheme.colorScheme.background,
                )
            }
        }
        Box(Modifier.fillMaxSize()) {
            ZimWebView(
                zim,
                start = model.lastUrl ?: home,
                onPage = { url, title ->
                    page = if (url == home) Label(null, zim.title) else label(title ?: "")
                    model.visited(url, title)
                },
                onProgress = { progress = it },
                onCreated = { web = it },
            )
            androidx.compose.animation.AnimatedVisibility(
                visible = searching,
                enter = fadeIn() + slideInVertically { -it / 24 },
                exit = fadeOut(),
            ) {
                Results(model, onPick = { go(it) })
            }
        }
    }
}

@Composable
private fun SearchBar(
    model: VaultModel,
    page: Label,
    searching: Boolean,
    onFocus: (Boolean) -> Unit,
    onLeading: () -> Unit,
    onOpen: () -> Unit,
) {
    val focus = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    var focused by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf(false) }
    val colors = MaterialTheme.colorScheme

    Row(
        Modifier
            .padding(start = 12.dp, end = 12.dp, top = 8.dp, bottom = 6.dp)
            .fillMaxWidth()
            .height(56.dp)
            .clip(CircleShape)
            .background(colors.surfaceContainerHigh)
            .clickable { focus.requestFocus(); keyboard?.show() },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconButton(onClick = onLeading, Modifier.padding(start = 4.dp)) {
            Crossfade(searching, label = "leading") { s ->
                if (s) Icon(Icons.AutoMirrored.Filled.ArrowBack, "Close search")
                else Icon(Icons.Default.Home, "Home", tint = colors.primary)
            }
        }
        Box(Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
            BasicTextField(
                value = model.query,
                onValueChange = model::onQuery,
                modifier = Modifier
                    .fillMaxWidth()
                    .focusRequester(focus)
                    .onFocusChanged { focused = it.isFocused; onFocus(it.isFocused) },
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = colors.onSurface),
                cursorBrush = SolidColor(colors.primary),
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = {
                    model.searchFullText()
                    // hide the keyboard so the results show; moving focus instead would let a
                    // hardware Enter's key-up "click" whatever got focus next
                    keyboard?.hide()
                }),
                decorationBox = { field ->
                    if (model.query.isEmpty()) {
                        if (focused) {
                            Text("Search manuals", style = MaterialTheme.typography.bodyLarge,
                                color = colors.onSurfaceVariant)
                        } else {
                            // at rest the bar names the page you're on, like a browser's address bar
                            Column {
                                page.overline?.let {
                                    Text(it, style = MaterialTheme.typography.labelSmall, color = colors.primary,
                                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                                }
                                Text(page.title, style = MaterialTheme.typography.bodyLarge, color = colors.onSurface,
                                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                    field()
                },
            )
        }
        if (model.query.isNotEmpty()) {
            IconButton(onClick = { model.onQuery("") }) { Icon(Icons.Default.Close, "Clear") }
        } else if (!focused) {
            Icon(Icons.Default.Search, null, tint = colors.onSurfaceVariant)
        }
        Box {
            IconButton(onClick = { menu = true }, Modifier.padding(end = 4.dp)) {
                Icon(Icons.Default.MoreVert, "More", tint = colors.onSurfaceVariant)
            }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                DropdownMenuItem(text = { Text("Open another ZIM file") }, onClick = { menu = false; onOpen() })
            }
        }
    }
}

@Composable
private fun Results(model: VaultModel, onPick: (String) -> Unit) {
    val colors = MaterialTheme.colorScheme
    val q = model.query.trim()
    Box(Modifier.fillMaxSize().background(colors.background)) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(bottom = 24.dp)) {
            if (q.isEmpty()) {
                if (model.recents.isEmpty()) {
                    item {
                        Text(
                            "Search titles as you type.\nPress Search to look through every page.",
                            Modifier.fillMaxWidth().padding(32.dp),
                            color = colors.onSurfaceVariant,
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                } else {
                    item { SectionLabel("Recent") }
                    items(model.recents, key = { it.url }) { r -> HitRow(label(r.title), null) { onPick(r.url) } }
                }
                return@LazyColumn
            }
            if (!model.fullText) {
                item {
                    Row(
                        Modifier
                            .padding(horizontal = 12.dp, vertical = 6.dp)
                            .fillMaxWidth()
                            .clip(MaterialTheme.shapes.medium)
                            .background(colors.primaryContainer)
                            .clickable { model.searchFullText() }
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Default.Search, null, tint = colors.onPrimaryContainer, modifier = Modifier.size(20.dp))
                        Spacer(Modifier.width(12.dp))
                        Text(
                            "Search every page for “$q”",
                            Modifier.weight(1f),
                            color = colors.onPrimaryContainer,
                            style = MaterialTheme.typography.bodyMedium,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Icon(Icons.AutoMirrored.Filled.ArrowForward, null, tint = colors.onPrimaryContainer,
                            modifier = Modifier.size(18.dp))
                    }
                }
            }
            if (model.fullText || model.results.isNotEmpty()) item {
                val n = model.results.size
                SectionLabel(
                    when {
                        model.fullText && model.searching -> "Searching every page…"
                        model.fullText -> "Full text · $n${if (n >= 60) "+" else ""} results"
                        else -> "Titles"
                    }
                )
            }
            if (model.fullText && !model.searching && model.results.isEmpty()) {
                item {
                    Text("No pages mention “$q”.", Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                        color = colors.onSurfaceVariant)
                }
            }
            items(model.results, key = { it.path }) { hit ->
                HitRow(label(hit.title), hit.snippet) { onPick(urlFor(hit.path)) }
            }
        }
        if (model.searching) {
            LinearProgressIndicator(Modifier.fillMaxWidth().height(2.dp), trackColor = colors.background)
        }
    }
}

@Composable
private fun SectionLabel(text: String) {
    Text(
        text.uppercase(),
        Modifier.padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 6.dp),
        style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
}

@Composable
private fun HitRow(label: Label, snippet: String?, onClick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Column(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 20.dp, vertical = 11.dp),
    ) {
        label.overline?.let {
            Text(it, style = MaterialTheme.typography.labelSmall, color = colors.primary,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(2.dp))
        }
        Text(label.title, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
        snippet?.takeIf { it.isNotBlank() }?.let {
            Spacer(Modifier.height(3.dp))
            Text(
                AnnotatedString.fromHtml(it),
                style = MaterialTheme.typography.bodySmall,
                color = colors.onSurfaceVariant,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun ZimWebView(
    zim: Zim,
    start: String,
    onPage: (url: String, title: String?) -> Unit,
    onProgress: (Int) -> Unit,
    onCreated: (WebView) -> Unit,
) {
    val dark = isSystemInDarkTheme()
    val bg = MaterialTheme.colorScheme.background.toArgb()
    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { ctx ->
            WebView(ctx).apply {
                setBackgroundColor(bg)  // no white flash between pages in dark mode
                settings.apply {
                    javaScriptEnabled = false
                    allowFileAccess = false
                    allowContentAccess = false
                    builtInZoomControls = true
                    displayZoomControls = false
                }
                webViewClient = ZimClient(zim, readerCss(dark), onPage)
                webChromeClient = object : WebChromeClient() {
                    override fun onProgressChanged(view: WebView, p: Int) = onProgress(p)
                }
                loadUrl(start)
                onCreated(this)
            }
        },
    )
}

/** Serves every request for [HOST] straight out of the archive; other links open in the browser. */
private class ZimClient(
    private val zim: Zim,
    private val css: String,
    private val onPage: (String, String?) -> Unit,
) : WebViewClient() {
    override fun shouldInterceptRequest(view: WebView, req: WebResourceRequest): WebResourceResponse? {
        if (req.url.host != HOST) return null
        val path = req.url.path?.removePrefix("/").orEmpty()
        if (path == "s/style.css") return text("text/css", css)
        val item = zim.item(path)
            ?: return WebResourceResponse("text/plain", "utf-8", 404, "Not found", null,
                ByteArrayInputStream("Not in this archive: $path".toByteArray()))
        if (path == zim.mainPath) return text("text/html", appHome(String(item.data.data)))
        val mime = item.mimetype.substringBefore(';').trim()
        return WebResourceResponse(
            mime,
            if (mime.startsWith("text/")) "utf-8" else null,
            ByteArrayInputStream(item.data.data),
        )
    }

    private fun text(mime: String, s: String) =
        WebResourceResponse(mime, "utf-8", ByteArrayInputStream(s.toByteArray()))

    override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
        if (req.url.host == HOST) return false
        try {
            view.context.startActivity(Intent(Intent.ACTION_VIEW, req.url))
        } catch (_: ActivityNotFoundException) {
        }
        return true
    }

    override fun onPageFinished(view: WebView, url: String) {
        if (url.startsWith(ORIGIN)) onPage(url, view.title)
    }
}
