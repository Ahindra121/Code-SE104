import { API_BASE_URL, API_URL } from "@/lib/api"
import { getStoredToken } from "@/lib/auth"

export function lessonMediaUrl(url?: string | null) {
  if (!url) return ""
  if (/^https?:\/\//i.test(url)) return url
  return `${API_BASE_URL}${url}`
}

export async function downloadLessonDocument(lessonId: number, documentName?: string | null) {
  const token = getStoredToken()
  const response = await fetch(`${API_URL}/lessons/${lessonId}/download-document`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!response.ok) throw new Error("Không tải được tài liệu")

  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement("a")
  link.href = url
  link.download = documentName || "lesson-document"
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
