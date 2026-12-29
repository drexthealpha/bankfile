const Empty = (props: React.ComponentProps<"div">) => (
  <div
    className="flex min-w-0 flex-1 flex-col items-center justify-center gap-6 rounded-lg border-dashed p-6 text-center text-balance md:p-12"
    {...props}
  />
)

const EmptyHeader = (props: React.ComponentProps<"div">) => (
  <div className="flex max-w-sm flex-col items-center gap-2 text-center" {...props} />
)

const EmptyMedia = (props: React.ComponentProps<"div">) => (
  <div className="mb-2 flex size-10 shrink-0 items-center justify-center rounded-lg bg-muted text-foreground [&_svg]:size-6" {...props} />
)

const EmptyTitle = (props: React.ComponentProps<"div">) => <div className="text-lg font-medium tracking-tight" {...props} />

const EmptyDescription = (props: React.ComponentProps<"div">) => <div className="text-sm/relaxed text-muted-foreground" {...props} />

export { Empty, EmptyHeader, EmptyTitle, EmptyDescription, EmptyMedia }
