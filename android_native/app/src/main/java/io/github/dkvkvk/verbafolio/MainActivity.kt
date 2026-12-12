package io.github.dkvkvk.verbafolio

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import android.content.Intent
import androidx.activity.viewModels
import io.github.dkvkvk.verbafolio.ui.FolioModel
import io.github.dkvkvk.verbafolio.ui.FolioApp

class MainActivity : ComponentActivity() {
    private val model by viewModels<FolioModel>()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null && intent.action == OFFLINE) model.offline.value = true
        setContent { FolioApp(model) }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == OFFLINE) model.offline.value = true
    }

    companion object {
        const val OFFLINE = "io.github.dkvkvk.verbafolio.OFFLINE"
    }
}
