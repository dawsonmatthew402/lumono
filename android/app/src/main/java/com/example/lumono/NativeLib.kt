package com.example.lumono

object NativeLib {
    init {
        System.loadLibrary("lumono_demo")
    }

    // Exported by lumoc:
    // Java_com_example_lumono_NativeLib_compute(JNIEnv*, jobject, jint) -> jint
    external fun compute(n: Int): Int
}
