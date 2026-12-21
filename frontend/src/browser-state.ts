// Keep in-tab state usable when browser privacy settings block storage.
function browserState(kind: "localStorage" | "sessionStorage") {
  const memory = new Map<string, string | null>()
  return {
    getItem(key: string) {
      if (memory.has(key)) return memory.get(key) ?? null
      try { return window[kind].getItem(key) } catch { return null }
    },
    setItem(key: string, value: string | null) {
      try {
        if (value === null) window[kind].removeItem(key)
        else window[kind].setItem(key, value)
        memory.delete(key)
      } catch { memory.set(key, value) }
    },
  }
}

export const tab = browserState("sessionStorage")
export const preferences = browserState("localStorage")
export const themeKey = "samjhauta.theme"
