# Local depth preview assets

These files are embedded by the V3 frontend. The preview runs offline. Updating
the weights or preprocessing also requires changing the cache version.

* Depth Anything V2 Small, quantized ONNX export by ONNX Community, Apache 2.0.
  [Pinned weights](https://huggingface.co/onnx-community/depth-anything-v2-small/blob/4472b7362082ad9968fee890ca0f1e5aca36b93d/onnx/model_quantized.onnx)
  are stored unchanged as `depth-anything-v2-small-u8.onnx`.
  SHA-256 `fcf51f1b230362b28690bb9d1809bf0431f29cad20534e3f589bd7285547f20d`.
  [Original project](https://github.com/DepthAnything/Depth-Anything-V2).
  See LICENSE-Depth-Anything.txt.
* [onnxruntime-web 1.23.2](https://www.npmjs.com/package/onnxruntime-web/v/1.23.2),
  Microsoft, MIT. Only the unmodified `dist/ort.wasm.bundle.min.mjs` and
  `dist/ort-wasm-simd-threaded.wasm` are used. See LICENSE-ONNXRuntime.txt
  and ThirdPartyNotices.txt.
