package com.example.lumonotester

object NativeLib {
    init {
        System.loadLibrary("lumono_tester")
    }

    external fun add(a: Int, b: Int): Int
    external fun fib(n: Int): Int
    external fun gcd(a: Int, b: Int): Int
    external fun sum_to(n: Int): Int
    external fun compute(n: Int): Int
}
