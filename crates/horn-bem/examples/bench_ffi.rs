//! Trusted in-process ctypes benchmark bridge. Build with:
//! cargo build -p horn-bem --release --features benchmark --example bench_ffi \
//!     --target-dir target/torch-metal-bench
//!
//! C ABI (all complex arrays are interleaved float real/imaginary pairs):
//! ```c
//! void *waveopt_bench_create(const char *json);
//! void waveopt_bench_destroy(void *handle);
//! const char *waveopt_bench_error(void);
//! void waveopt_bench_free_string(char *json);
//! char *waveopt_bench_run(void *handle, const char *json,
//!                         float *matrices, float *rhs, float *pressures);
//! ```
//!
//! Safety contract: JSON pointers must address valid NUL-terminated UTF-8.
//! Handles must come from create, remain alive during calls, and be destroyed
//! exactly once. Used arrays must be aligned, contiguous, nonoverlapping and
//! exclusively accessible during a call, with capacity for B*N*N complex32
//! matrices (ROW MAJOR) or B*N complex32 vectors. Capacity cannot be discovered
//! from raw pointers. Unused pointers may be NULL: reference uses none, assemble
//! uses matrices/rhs, evaluate uses only pressures, LU uses all three. LU leaves
//! matrices/rhs unchanged. Error returns are NULL; output buffers may be partially
//! written on failure. The thread-local error pointer is borrowed until the next
//! bridge call on that thread. Run strings are owned and must be released using
//! free_string (use ctypes.c_void_p, not c_char_p, as run's restype).
//!
//! Panics are caught, but invalid pointers, OOM aborts and data races cannot be.
//! Each call performs real work without caching factors; repeat calls for warm
//! timings, or load in a fresh process for a cold baseline. Set RAYON_NUM_THREADS
//! before create to configure the production worker pool.

use horn_bem::{benchmark, PreparedProblem};
use num_complex::Complex32;
use std::cell::RefCell;
use std::ffi::{c_char, c_void, CStr, CString};
use std::panic::{catch_unwind, AssertUnwindSafe};

thread_local! {
    static ERROR: RefCell<CString> = RefCell::new(CString::default());
}

fn boundary<T: Default>(f: impl FnOnce() -> Result<T, String>) -> T {
    let result = catch_unwind(AssertUnwindSafe(|| {
        ERROR.with(|e| *e.borrow_mut() = CString::default());
        f()
    }));
    let message = match result {
        Ok(Ok(value)) => return value,
        Ok(Err(message)) => message,
        Err(payload) => {
            let detail = payload
                .downcast_ref::<String>()
                .map(String::as_str)
                .or_else(|| payload.downcast_ref::<&str>().copied())
                .unwrap_or("unknown Rust panic");
            format!("benchmark panic: {detail}")
        }
    };
    ERROR.with(|e| *e.borrow_mut() = CString::new(message.replace('\0', "\\0")).unwrap());
    T::default()
}

unsafe fn text<'a>(json: *const c_char) -> Result<&'a str, String> {
    if json.is_null() {
        return Err("JSON pointer is null".into());
    }
    CStr::from_ptr(json).to_str().map_err(|e| e.to_string())
}

#[no_mangle]
/// # Safety
/// `json` must satisfy the module's C string contract.
pub unsafe extern "C" fn waveopt_bench_create(json: *const c_char) -> *mut c_void {
    boundary(|| {
        let prep = benchmark::create(text(json)?)?;
        Ok(Box::into_raw(Box::new(prep)).cast())
    })
}

#[no_mangle]
/// # Safety
/// A non-null handle must be live, uniquely owned, and not in use by another call.
pub unsafe extern "C" fn waveopt_bench_destroy(handle: *mut c_void) {
    boundary(|| {
        if !handle.is_null() {
            if !(handle as usize).is_multiple_of(std::mem::align_of::<PreparedProblem>()) {
                return Err("handle is misaligned".into());
            }
            drop(Box::from_raw(handle.cast::<PreparedProblem>()));
        }
        Ok(())
    })
}

#[no_mangle]
pub extern "C" fn waveopt_bench_error() -> *const c_char {
    catch_unwind(|| ERROR.with(|e| e.borrow().as_ptr()))
        .unwrap_or(c"cannot access benchmark error".as_ptr())
}

#[no_mangle]
/// # Safety
/// A non-null pointer must be an unfreed string returned by `waveopt_bench_run`.
pub unsafe extern "C" fn waveopt_bench_free_string(json: *mut c_char) {
    boundary(|| {
        if !json.is_null() {
            drop(CString::from_raw(json));
        }
        Ok(())
    })
}

#[no_mangle]
/// # Safety
/// All arguments must satisfy the handle, string and array contracts above.
pub unsafe extern "C" fn waveopt_bench_run(
    handle: *mut c_void,
    json: *const c_char,
    matrices: *mut f32,
    rhs: *mut f32,
    pressures: *mut f32,
) -> *mut c_char {
    boundary(|| {
        if handle.is_null() {
            return Err("handle is null".into());
        }
        if !(handle as usize).is_multiple_of(std::mem::align_of::<PreparedProblem>()) {
            return Err("handle is misaligned".into());
        }
        let prep = &*handle.cast::<PreparedProblem>();
        let request: benchmark::Request =
            serde_json::from_str(text(json)?).map_err(|e| e.to_string())?;
        let lengths = request.lengths(prep)?;
        let pointers = [matrices, rhs, pressures];
        let names = ["matrices", "rhs", "pressures"];
        let mut ranges = [(0usize, 0usize); 3];
        for i in 0..3 {
            if lengths[i] == 0 {
                continue;
            }
            if pointers[i].is_null() {
                return Err(format!("{} pointer is null", names[i]));
            }
            let start = pointers[i] as usize;
            if !start.is_multiple_of(std::mem::align_of::<Complex32>()) {
                return Err(format!("{} pointer is misaligned", names[i]));
            }
            let end = start
                .checked_add(lengths[i] * std::mem::size_of::<Complex32>())
                .ok_or("pointer range overflow")?;
            for &(lo, hi) in &ranges[..i] {
                if start < hi && lo < end {
                    return Err("used array pointers must not overlap".into());
                }
            }
            ranges[i] = (start, end);
        }
        let mut arrays = pointers.into_iter().zip(lengths).map(|(pointer, len)| {
            if len == 0 {
                &mut [] as &mut [Complex32]
            } else {
                // num_complex::Complex is repr(C), with adjacent re/im fields.
                std::slice::from_raw_parts_mut(pointer.cast::<Complex32>(), len)
            }
        });
        let output = benchmark::run(
            prep,
            &request,
            arrays.next().unwrap(),
            arrays.next().unwrap(),
            arrays.next().unwrap(),
        )?;
        let output = serde_json::to_string(&output).map_err(|e| e.to_string())?;
        Ok(CString::new(output).map_err(|e| e.to_string())?.into_raw())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ptr;

    #[test]
    fn errors_and_panics_do_not_cross_abi() {
        unsafe {
            assert!(waveopt_bench_create(ptr::null()).is_null());
            assert!(CStr::from_ptr(waveopt_bench_error())
                .to_str()
                .unwrap()
                .contains("null"));
            assert!(waveopt_bench_run(
                ptr::null_mut(),
                c"{}".as_ptr(),
                ptr::null_mut(),
                ptr::null_mut(),
                ptr::null_mut()
            )
            .is_null());
            let result: *mut c_char = boundary(|| panic!("test panic"));
            assert!(result.is_null());
            assert!(CStr::from_ptr(waveopt_bench_error())
                .to_str()
                .unwrap()
                .contains("test panic"));
            waveopt_bench_destroy(ptr::null_mut());
            waveopt_bench_free_string(ptr::null_mut());
        }
    }

    #[test]
    fn abi_round_trip_and_pointer_validation() {
        let mesh = horn_bem::testing::icosphere(0.1, 1, 1);
        let n = mesh.triangles.len();
        let input = CString::new(
            serde_json::json!({
                "mesh": mesh,
                "velocities": {"1": [1.0, 0.0]},
                "observation_points": [[0.0, 0.0, 2.0]],
            })
            .to_string(),
        )
        .unwrap();
        unsafe {
            let handle = waveopt_bench_create(input.as_ptr());
            assert!(!handle.is_null());
            let mut a = vec![0.0f32; 2 * n * n];
            let mut b = vec![0.0f32; 2 * n];
            let mut p = vec![0.0f32; 2 * n];
            let assemble = c"{\"action\":\"assemble\",\"frequencies\":[100.0]}";
            assert!(waveopt_bench_run(
                handle,
                assemble.as_ptr(),
                ptr::null_mut(),
                b.as_mut_ptr(),
                ptr::null_mut()
            )
            .is_null());
            assert!(CStr::from_ptr(waveopt_bench_error())
                .to_str()
                .unwrap()
                .contains("matrices pointer is null"));
            assert!(waveopt_bench_run(
                handle,
                assemble.as_ptr(),
                a.as_mut_ptr(),
                a.as_mut_ptr(),
                ptr::null_mut()
            )
            .is_null());
            assert!(CStr::from_ptr(waveopt_bench_error())
                .to_str()
                .unwrap()
                .contains("overlap"));
            // Repeat on the same prepared handle to exercise cold and warm calls.
            for _ in 0..2 {
                for (action, ap, bp, pp) in [
                    (
                        "reference",
                        ptr::null_mut(),
                        ptr::null_mut(),
                        ptr::null_mut(),
                    ),
                    ("assemble", a.as_mut_ptr(), b.as_mut_ptr(), ptr::null_mut()),
                    ("lu", a.as_mut_ptr(), b.as_mut_ptr(), p.as_mut_ptr()),
                    ("evaluate", ptr::null_mut(), ptr::null_mut(), p.as_mut_ptr()),
                ] {
                    let request = CString::new(
                        serde_json::json!({"action": action, "frequencies": [100.0]}).to_string(),
                    )
                    .unwrap();
                    let result = waveopt_bench_run(handle, request.as_ptr(), ap, bp, pp);
                    assert!(
                        !result.is_null(),
                        "{}",
                        CStr::from_ptr(waveopt_bench_error()).to_str().unwrap()
                    );
                    let output: serde_json::Value =
                        serde_json::from_slice(CStr::from_ptr(result).to_bytes()).unwrap();
                    assert_eq!(output["n"], n);
                    if matches!(action, "reference" | "evaluate") {
                        assert_eq!(
                            output["results"][0]["surface_pressure"]
                                .as_array()
                                .unwrap()
                                .len(),
                            n
                        );
                    }
                    waveopt_bench_free_string(result);
                }
            }
            waveopt_bench_destroy(handle);
        }
    }
}
