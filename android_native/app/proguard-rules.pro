# WorkManager stores the worker class name on disk across signed app upgrades.
-keep class io.github.dkvkvk.verbafolio.data.AssetWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}

# Room resolves its generated database implementation by name.
-keepnames class io.github.dkvkvk.verbafolio.data.LearningDatabase
-keep class io.github.dkvkvk.verbafolio.data.LearningDatabase_Impl { public <init>(); }
