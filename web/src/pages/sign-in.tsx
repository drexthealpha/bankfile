import { LogInIcon } from "lucide-react"
import { Ask, Task } from "@/components/parts"
import { api, setToken, type Json } from "@/lib/server"

export function SignIn({ about }: { about: Json }) {
  return (
    <div className="mx-auto max-w-sm">
      <Task icon={LogInIcon} title={about.company} text="No supplier invoice gets paid twice by mistake, or paid to a thief.">
        <Ask
          icon={LogInIcon}
          label="Sign in"
          send={async (said) => {
            setToken((await api("login", said)).token)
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
