import { useSyncExternalStore } from "react"

function subscribe(refresh: () => void) {
  window.addEventListener("storage", refresh)
  window.addEventListener("profile-photo", refresh)
  return () => {
    window.removeEventListener("storage", refresh)
    window.removeEventListener("profile-photo", refresh)
  }
}

export function photoKey(id: string) {
  return "samjhauta:photo:" + id
}

export function usePhoto(id: string) {
  return useSyncExternalStore(subscribe, () => {
    try {
      const photo = localStorage.getItem(photoKey(id))
      return photo?.startsWith("data:image/jpeg;base64,") ? photo : ""
    } catch { return "" }
  })
}

export async function cropPhoto(file: File) {
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 5242880)
    throw new Error("Unsupported photo")
  const image = await createImageBitmap(file)
  try {
    const canvas = document.createElement("canvas")
    canvas.width = canvas.height = 256
    const context = canvas.getContext("2d")!
    const side = Math.min(image.width, image.height)
    context.fillStyle = "#fffaf1"
    context.fillRect(0, 0, 256, 256)
    context.drawImage(image, (image.width-side)/2, (image.height-side)/2, side, side, 0, 0, 256, 256)
    return canvas.toDataURL("image/jpeg", .88)
  } finally { image.close() }
}
