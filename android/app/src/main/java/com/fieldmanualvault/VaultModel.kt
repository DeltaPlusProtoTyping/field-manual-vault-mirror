package com.fieldmanualvault

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class Recent(val title: String, val url: String)

class VaultModel(app: Application) : AndroidViewModel(app) {
    private val prefs = app.getSharedPreferences("vault", 0)

    var zim by mutableStateOf<Zim?>(null)
        private set
    var loading by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        private set

    var query by mutableStateOf("")
        private set
    var results by mutableStateOf<List<Hit>>(emptyList())
        private set
    var fullText by mutableStateOf(false)
        private set
    var searching by mutableStateOf(false)
        private set
    private var job: Job? = null

    /** Last page shown, restored on the next launch. */
    val lastUrl: String? get() = prefs.getString("lastUrl", null)

    /** Recently read pages, newest first, shown when the search box is empty. */
    var recents by mutableStateOf(loadRecents())
        private set

    fun visited(url: String, title: String?) {
        prefs.edit { putString("lastUrl", url) }
        if (title.isNullOrBlank() || url == zim?.let { ORIGIN + Uri.encode(it.mainPath, "/") }) return
        recents = (listOf(Recent(title, url)) + recents.filter { it.url != url }).take(12)
        saveList("recents", recents)
    }

    private fun loadRecents(): List<Recent> = loadList("recents")

    private fun loadList(key: String): List<Recent> = runCatching {
        val a = JSONArray(prefs.getString(key, "[]"))
        List(a.length()) { a.getJSONObject(it).let { o -> Recent(o.getString("t"), o.getString("u")) } }
    }.getOrDefault(emptyList())

    private fun saveList(key: String, list: List<Recent>) {
        val json = JSONArray(list.map { JSONObject().put("t", it.title).put("u", it.url) })
        prefs.edit { putString(key, json.toString()) }
    }

    // ------------------------------------------------------------ reading settings

    var look by mutableStateOf(runCatching { Look.valueOf(prefs.getString("look", "")!!) }.getOrDefault(Look.SYSTEM))
        private set
    /** WebView text zoom, percent. */
    var textZoom by mutableIntStateOf(prefs.getInt("textZoom", 100))
        private set

    fun chooseLook(l: Look) {
        look = l
        prefs.edit { putString("look", l.name) }
    }

    fun changeTextZoom(z: Int) {
        textZoom = z.coerceIn(70, 220)
        prefs.edit { putInt("textZoom", textZoom) }
    }

    // ------------------------------------------------------------ bookmarks

    /** Starred pages, newest first. Kept when another ZIM is opened: full and lite share paths. */
    var bookmarks by mutableStateOf(loadList("bookmarks"))
        private set

    fun isBookmarked(url: String) = bookmarks.any { it.url == url }

    fun toggleBookmark(url: String, title: String) {
        bookmarks = if (isBookmarked(url)) bookmarks.filter { it.url != url }
        else listOf(Recent(title, url)) + bookmarks
        saveList("bookmarks", bookmarks)
    }

    // ------------------------------------------------------------ reading position

    private val positions = app.getSharedPreferences("positions", 0)

    /** How far down [url] was read, 0..1; pages without a fragment reopen there. */
    fun position(url: String): Float = positions.getFloat(url.substringBefore('#'), 0f)

    fun savePosition(url: String, fraction: Float) {
        val key = url.substringBefore('#')
        if (fraction < 0.02f) {
            if (positions.contains(key)) positions.edit { remove(key) }
            return
        }
        positions.edit {
            putFloat(key, fraction)
            // keep the file small: drop arbitrary old entries past a few hundred pages
            val all = positions.all
            if (all.size > 400) all.keys.take(all.size - 400).forEach { remove(it) }
        }
    }

    init {
        val saved = prefs.getString("zim", null)?.let(Uri::parse)
        (saved ?: localZims().firstOrNull()?.let(Uri::fromFile))?.let { open(it, remember = false) }
    }

    /**
     * ZIMs copied into the app's own folders (Android/data/com.fieldmanualvault/files on the phone
     * or SD card), which need no permission to read; biggest first so the full archive wins.
     */
    fun localZims(): List<File> =
        getApplication<Application>().getExternalFilesDirs(null).filterNotNull()
            .flatMap { it.listFiles { f -> f.name.endsWith(".zim", ignoreCase = true) }.orEmpty().toList() }
            .sortedByDescending { it.length() }

    fun open(uri: Uri, remember: Boolean = true) {
        viewModelScope.launch {
            loading = true
            error = null
            try {
                if (remember) {
                    // only picker URIs can be kept across restarts; "open with" ones are one-shot
                    runCatching {
                        getApplication<Application>().contentResolver
                            .takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                }
                val z = withContext(Dispatchers.IO) { Zim.open(getApplication(), uri) }
                val old = zim
                zim = z
                job?.cancel()
                results = emptyList()
                // let the old page and any running search let go before freeing it
                old?.let { launch { delay(3000); it.close() } }
                if (remember) {
                    prefs.edit { putString("zim", uri.toString()); remove("lastUrl"); remove("recents") }
                    recents = emptyList()
                }
            } catch (e: Exception) {
                error = "Couldn't open that file: ${e.message ?: e.javaClass.simpleName}"
            } finally {
                loading = false
            }
        }
    }

    /** Title suggestions as the user types. */
    fun onQuery(q: String) {
        query = q
        fullText = false
        runSearch(q, debounceMs = 120) { z -> z.suggest(q) }
    }

    /** Full-text search when the user presses Search. */
    fun searchFullText() {
        val q = query.trim()
        if (q.isEmpty()) return
        fullText = true
        runSearch(q, debounceMs = 0) { z -> z.search(q) }
    }

    fun clearSearch() {
        job?.cancel()
        query = ""
        results = emptyList()
        fullText = false
        searching = false
    }

    private fun runSearch(q: String, debounceMs: Long, find: (Zim) -> List<Hit>) {
        job?.cancel()
        val z = zim ?: return
        if (q.isBlank()) {
            results = emptyList()
            searching = false
            return
        }
        job = viewModelScope.launch {
            delay(debounceMs)
            searching = true
            results = try {
                withContext(Dispatchers.IO) { find(z) }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                android.util.Log.w("FMV", "search failed: $q", e)
                emptyList()
            }
            searching = false
        }
    }

    override fun onCleared() {
        zim?.close()
    }
}
