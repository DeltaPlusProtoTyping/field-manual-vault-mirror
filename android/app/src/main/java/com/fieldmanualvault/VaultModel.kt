package com.fieldmanualvault

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.getValue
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
        val json = JSONArray(recents.map { JSONObject().put("t", it.title).put("u", it.url) })
        prefs.edit { putString("recents", json.toString()) }
    }

    private fun loadRecents(): List<Recent> = runCatching {
        val a = JSONArray(prefs.getString("recents", "[]"))
        List(a.length()) { a.getJSONObject(it).let { o -> Recent(o.getString("t"), o.getString("u")) } }
    }.getOrDefault(emptyList())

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
