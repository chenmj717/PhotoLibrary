const configuredBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim()
// Same-origin by default: FastAPI serves the built frontend in production, and
// the Vite dev server proxies /api to the backend during development.
const apiBaseUrl = configuredBaseUrl || window.location.origin

export function resolveApiUrl(path: string): string {
  if (!path.startsWith('/') || path.startsWith('//')) {
    throw new Error(`API 路径必须以 / 开头：${path}`)
  }
  try {
    return new URL(path, apiBaseUrl).toString()
  } catch {
    throw new Error('VITE_API_BASE_URL 配置无效')
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const url = resolveApiUrl(path)
  let response: Response
  try {
    response = await fetch(url, {
      ...init,
      headers: init?.body
        ? (init.body instanceof FormData
          ? init?.headers
          : { 'Content-Type': 'application/json', ...(init?.headers ?? {}) })
        : init?.headers,
    })
  } catch {
    throw new Error(`后端不可用：${path}`)
  }
  if (!response.ok) {
    let detail = ''
    try {
      const payload = (await response.json()) as { detail?: unknown }
      if (typeof payload.detail === 'string') {
        detail = `：${payload.detail}`
      } else if (Array.isArray(payload.detail)) {
        detail = '：' + payload.detail
          .map((item) => {
            if (item && typeof item === 'object' && 'msg' in item) return String((item as { msg: unknown }).msg)
            return JSON.stringify(item)
          })
          .join('；')
      }
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(`HTTP ${response.status}（${path}）${detail}`)
  }
  try {
    return (await response.json()) as T
  } catch {
    throw new Error(`接口返回的 JSON 无效：${path}`)
  }
}