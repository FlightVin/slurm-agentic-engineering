#!/usr/bin/env python3
"""Small GPU workload for tests/test-babel-integration.sh (stdlib only; needs an NVIDIA driver).

Computes y = a*x + y on 2^20 floats with a hand-written PTX kernel, launched through the CUDA
driver API (libcuda), so no framework has to be installed. Checks every element on the host and
prints one JSON line. Exits non-zero on any CUDA error or a wrong result.
"""
import array
import ctypes
import json
import socket
import sys
import time

PTX = b"""
.version 6.0
.target sm_50
.address_size 64
.visible .entry saxpy(.param .u64 px, .param .u64 py, .param .f32 pa, .param .u32 pn)
{
    .reg .pred p;
    .reg .b32 r<5>;
    .reg .f32 f<4>;
    .reg .b64 rd<8>;
    ld.param.u64 rd1, [px];
    ld.param.u64 rd2, [py];
    ld.param.f32 f1, [pa];
    ld.param.u32 r1, [pn];
    mov.u32 r2, %ctaid.x;
    mov.u32 r3, %ntid.x;
    mov.u32 r4, %tid.x;
    mad.lo.s32 r2, r2, r3, r4;
    setp.ge.u32 p, r2, r1;
    @p bra DONE;
    cvta.to.global.u64 rd3, rd1;
    cvta.to.global.u64 rd4, rd2;
    mul.wide.u32 rd5, r2, 4;
    add.s64 rd6, rd3, rd5;
    add.s64 rd7, rd4, rd5;
    ld.global.f32 f2, [rd6];
    ld.global.f32 f3, [rd7];
    fma.rn.f32 f3, f1, f2, f3;
    st.global.f32 [rd7], f3;
DONE:
    ret;
}
"""

c = ctypes
cu = c.CDLL("libcuda.so.1")
cu.cuLaunchKernel.argtypes = [c.c_void_p, c.c_uint, c.c_uint, c.c_uint, c.c_uint, c.c_uint, c.c_uint,
                              c.c_uint, c.c_void_p, c.POINTER(c.c_void_p), c.POINTER(c.c_void_p)]
cu.cuMemAlloc_v2.argtypes = [c.POINTER(c.c_uint64), c.c_size_t]
cu.cuMemcpyHtoD_v2.argtypes = [c.c_uint64, c.c_void_p, c.c_size_t]
cu.cuMemcpyDtoH_v2.argtypes = [c.c_void_p, c.c_uint64, c.c_size_t]
cu.cuMemFree_v2.argtypes = [c.c_uint64]


def check(rc, what):
    if rc != 0:
        msg = c.c_char_p()
        cu.cuGetErrorString(rc, c.byref(msg))
        raise RuntimeError(f"{what} failed: CUDA error {rc} ({(msg.value or b'?').decode()})")


def main():
    check(cu.cuInit(0), "cuInit")
    dev = c.c_int()
    check(cu.cuDeviceGet(c.byref(dev), 0), "cuDeviceGet")
    name = c.create_string_buffer(256)
    check(cu.cuDeviceGetName(name, 256, dev), "cuDeviceGetName")
    ctx = c.c_void_p()
    check(cu.cuDevicePrimaryCtxRetain(c.byref(ctx), dev), "cuDevicePrimaryCtxRetain")
    check(cu.cuCtxSetCurrent(ctx), "cuCtxSetCurrent")
    mod, fn = c.c_void_p(), c.c_void_p()
    check(cu.cuModuleLoadData(c.byref(mod), c.c_char_p(PTX)), "cuModuleLoadData")
    check(cu.cuModuleGetFunction(c.byref(fn), mod, b"saxpy"), "cuModuleGetFunction")

    n, a = 1 << 20, 2.0
    x = array.array("f", (float(i % 1000) for i in range(n)))
    y = array.array("f", [1.0]) * n
    nbytes = n * 4
    dx, dy = c.c_uint64(), c.c_uint64()
    check(cu.cuMemAlloc_v2(c.byref(dx), nbytes), "cuMemAlloc x")
    check(cu.cuMemAlloc_v2(c.byref(dy), nbytes), "cuMemAlloc y")
    check(cu.cuMemcpyHtoD_v2(dx.value, x.buffer_info()[0], nbytes), "copy x")
    check(cu.cuMemcpyHtoD_v2(dy.value, y.buffer_info()[0], nbytes), "copy y")

    ca, cn = c.c_float(a), c.c_uint32(n)
    params = (c.c_void_p * 4)(c.addressof(dx), c.addressof(dy), c.addressof(ca), c.addressof(cn))
    block = 256
    t0 = time.perf_counter()
    check(cu.cuLaunchKernel(fn, (n + block - 1) // block, 1, 1, block, 1, 1, 0, None, params, None), "cuLaunchKernel")
    check(cu.cuCtxSynchronize(), "cuCtxSynchronize")
    kernel_ms = (time.perf_counter() - t0) * 1000

    out = array.array("f", [0.0]) * n
    check(cu.cuMemcpyDtoH_v2(out.buffer_info()[0], dy.value, nbytes), "copy back")
    err = max(abs(out[i] - (a * x[i] + 1.0)) for i in range(n))
    cu.cuMemFree_v2(dx.value)
    cu.cuMemFree_v2(dy.value)
    ok = err == 0.0
    print(json.dumps({"ok": ok, "device": name.value.decode(), "n": n, "max_abs_err": err,
                      "kernel_ms": round(kernel_ms, 3), "host": socket.gethostname()}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
