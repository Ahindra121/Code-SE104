export function SimpleBarChart({ data }: { data: { name: string; value: number }[] }) {
  const maxValue = Math.max(1, ...data.map((d) => d.value))

  return (
    <div className="space-y-3">
      {data.map((item, index) => (
        <div key={index} className="space-y-1">
          <div className="flex justify-between text-sm">
            <span className="text-muted-foreground">{item.name}</span>
            <span className="font-medium text-foreground">{item.value.toLocaleString("vi-VN")}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full rounded-full bg-primary transition-all"
              style={{ width: `${(item.value / maxValue) * 100}%` }}
            />
          </div>
        </div>
      ))}
    </div>
  )
}

export function SimpleLineChart({ data }: { data: { month: string; enrollment_list_value: number; users: number }[] }) {
  const maxEnrollmentValue = Math.max(1, ...data.map((item) => item.enrollment_list_value))
  const maxUsers = Math.max(1, ...data.map((item) => item.users))

  return (
    <div className="flex h-48 items-end gap-2">
      {data.map((item, index) => (
        <div key={index} className="flex flex-1 flex-col items-center gap-2">
          <div className="flex w-full items-end gap-1">
            <div
              className="w-1/2 rounded-t bg-primary/30"
              title={`Giá trị ghi danh ${item.enrollment_list_value.toLocaleString("vi-VN")}đ`}
              style={{ height: `${(item.enrollment_list_value / maxEnrollmentValue) * 150}px` }}
            />
            <div
              className="w-1/2 rounded-t bg-primary"
              title={`${item.users.toLocaleString("vi-VN")} người dùng`}
              style={{ height: `${(item.users / maxUsers) * 150}px` }}
            />
          </div>
          <span className="text-xs text-muted-foreground">{item.month}</span>
        </div>
      ))}
    </div>
  )
}
