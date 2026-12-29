package com.example.lumono

import android.app.Activity
import android.os.Bundle
import android.util.Log
import android.widget.TextView

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val result = NativeLib.compute(10)
        Log.i("LumonoDemo", "Lumono compute(10) = $result")
        val view = TextView(this)
        view.text = "Lumono compute(10) = $result"
        setContentView(view)
    }
}
