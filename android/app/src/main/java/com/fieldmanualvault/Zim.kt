package com.fieldmanualvault

import android.content.Context
import android.net.Uri
import android.os.ParcelFileDescriptor
import org.kiwix.libkiwix.JNIKiwix
import org.kiwix.libzim.Archive
import org.kiwix.libzim.FdInput
import org.kiwix.libzim.Item
import org.kiwix.libzim.Query
import org.kiwix.libzim.Searcher
import org.kiwix.libzim.SuggestionSearcher
import java.io.Closeable

data class Hit(val title: String, val path: String, val snippet: String?)

/**
 * One open ZIM archive. Pages and images are read straight out of the file on demand, so an
 * 8 GB archive costs no more memory than a small one. Reads are thread-safe; the searchers are not.
 */
class Zim private constructor(private val fd: ParcelFileDescriptor, private val archive: Archive) : Closeable {
    private val suggester by lazy { SuggestionSearcher(archive) }
    private val searcher by lazy { Searcher(archive) }

    val title: String = runCatching { archive.getMetadata("Title") }.getOrDefault("Field Manual Vault")
    val mainPath: String = archive.mainEntry.getItem(true).path
    val hasFulltext: Boolean = archive.hasFulltextIndex()

    /** Content at [path], following redirects; null if there is none. */
    fun item(path: String): Item? =
        if (archive.hasEntryByPath(path)) archive.getEntryByPath(path).getItem(true) else null

    /** Title matches, for search-as-you-type. */
    @Synchronized
    fun suggest(q: String, n: Int = 30): List<Hit> {
        val it = suggester.suggest(q).getResults(0, n)
        val out = mutableListOf<Hit>()
        while (it.hasNext()) {
            val s = it.next()
            // a title match's snippet is just the title again
            out += Hit(s.title, s.path, null)
        }
        return out
    }

    /** Full-text matches, best first, with a highlighted snippet. */
    @Synchronized
    fun search(q: String, n: Int = 60): List<Hit> {
        val it = searcher.search(Query(q)).getResults(0, n)
        val out = mutableListOf<Hit>()
        while (it.hasNext()) {
            val snippet = it.snippet  // getters read the result next() is about to return
            val e = it.next()
            out += Hit(e.title, e.path, snippet)
        }
        return out
    }

    override fun close() {
        archive.dispose()
        fd.close()
    }

    companion object {
        private var loaded = false

        /** Opens a ZIM picked through the system file picker (works for SD cards too). */
        fun open(context: Context, uri: Uri): Zim {
            synchronized(this) {
                if (!loaded) {
                    JNIKiwix(context.applicationContext)  // loads the native libraries
                    loaded = true
                }
            }
            val fd = context.contentResolver.openFileDescriptor(uri, "r")
                ?: error("Can't open $uri")
            return try {
                Zim(fd, Archive(FdInput(fd.fileDescriptor, 0, fd.statSize)))
            } catch (e: Exception) {
                fd.close()
                throw e
            }
        }
    }
}
