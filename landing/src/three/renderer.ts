import type { WebGLRenderer } from 'three'

/** Shader status checks stall the GPU on every compile; keep them for development. */
export function configureRenderer(gl: WebGLRenderer): void {
  gl.debug.checkShaderErrors = import.meta.env.DEV
}
