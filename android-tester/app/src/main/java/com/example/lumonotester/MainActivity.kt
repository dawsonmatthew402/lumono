package com.example.lumonotester

import android.app.Activity
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.util.Log
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    private lateinit var resultView: TextView
    private lateinit var statusView: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setTitle("Lumono Tester")
        val pad = (16 * resources.displayMetrics.density).toInt()

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }

        val header = TextView(this).apply {
            text = "Lumono Android Test Tool"
            textSize = 22f
        }

        val device = TextView(this).apply {
            val abis = Build.SUPPORTED_ABIS?.joinToString(", ") ?: "unknown"
            text = "Device: ${Build.MANUFACTURER} ${Build.MODEL}\n" +
                "Android: ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})\n" +
                "ABIs: $abis"
            textSize = 14f
            setPadding(0, pad / 2, 0, pad / 2)
        }

        statusView = TextView(this).apply { textSize = 18f }
        resultView = TextView(this).apply {
            textSize = 14f
            setTextIsSelectable(true)
            typeface = Typeface.MONOSPACE
        }

        val runButton = Button(this).apply {
            text = "Run native tests"
            setOnClickListener { runTests() }
        }

        root.addView(header)
        root.addView(device)
        root.addView(statusView)
        root.addView(runButton)
        root.addView(resultView)

        setContentView(ScrollView(this).apply { addView(root) })
        runTests()
    }

    private fun runTests() {
        val lines = mutableListOf<String>()
        var passed = 0
        var total = 0

        fun check(name: String, expected: Int, actual: Int) {
            total++
            val ok = expected == actual
            if (ok) passed++
            lines.add((if (ok) "PASS" else "FAIL") + " " + name +
                ": expected=" + expected + " actual=" + actual)
        }

        try {
            check("add(2,3)", 5, NativeLib.add(2, 3))
            check("fib(10)", 55, NativeLib.fib(10))
            check("gcd(48,18)", 6, NativeLib.gcd(48, 18))
            check("sum_to(1000)", 500500, NativeLib.sum_to(1000))
            check("compute(10)", 183, NativeLib.compute(10))
        } catch (t: Throwable) {
            statusView.text = "NATIVE LOAD/RUN ERROR"
            resultView.text = t.toString()
            Log.e("LumonoTester", "native test error", t)
            return
        }

        statusView.text = if (passed == total) "ALL PASS ($passed/$total)" else "FAILURES ($passed/$total)"
        resultView.text = lines.joinToString("\n")
        Log.i("LumonoTester", "tests: $passed/$total\n" + lines.joinToString("\n"))
    }
}
