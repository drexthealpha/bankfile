import { LogInIcon } from "lucide-react"
import { Ask, Task } from "@/components/parts"
import type { About } from "@/lib/answers"
import { api, setToken } from "@/lib/server"

export function SignIn({ about }: { about: About }) {
  return (
    <div className="mx-auto max-w-sm">
      <Task
        icon={LogInIcon}
        title={about.company}
        text="A bill is paid again only if a second person agrees, and only where the supplier said."
      >
        <Ask
          icon={LogInIcon}
          label="Sign in"
          send={async (said) => {
            setToken((await api<{ token: string }>("login", said)).token)
            location.reload()
          }}
          fields={[
            { name: "name", label: "Name", more: "username" },
            { name: "password", label: "Password", type: "password", more: "current-password" },
          ]}
        />
      </Task>
    </div>
  )
}
