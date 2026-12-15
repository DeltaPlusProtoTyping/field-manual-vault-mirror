plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "com.fieldmanualvault"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.fieldmanualvault"
        minSdk = 24
        targetSdk = 36
        versionCode = 2
        versionName = "0.2.0"
        // phones are arm64; x86_64 is for the emulator
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }

    // Release signing comes from the environment (GitHub Actions secrets); without it the release APK is unsigned.
    val keystore = System.getenv("FMV_KEYSTORE")?.let(::file)?.takeIf { it.exists() }
    signingConfigs {
        if (keystore != null) create("release") {
            storeFile = keystore
            storePassword = System.getenv("FMV_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("FMV_KEY_ALIAS") ?: "fmv"
            keyPassword = System.getenv("FMV_KEYSTORE_PASSWORD")
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            if (keystore != null) signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }
    kotlinOptions {
        jvmTarget = "11"
    }
    buildFeatures {
        compose = true
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.viewmodel.ktx)
    implementation(libs.androidx.activity.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.material3)
    implementation(libs.libkiwix)
    debugImplementation(libs.androidx.ui.tooling)
}
