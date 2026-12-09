import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"
import { clsx, type ClassValue } from "clsx"
import type { ComponentProps } from "react"
import { twMerge } from "tailwind-merge"
import { Flower } from "./wedding-art"

function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

const buttonVariants = cva("button", {
  variants: { variant: { default: "button-primary", outline: "button-outline", ghost: "button-ghost" } },
  defaultVariants: { variant: "default" },
})

export function Button({ asChild, className, variant, ...props }: ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Element = asChild ? Slot : "button"
  return <Element data-slot="button" className={cn(buttonVariants({ variant }), className)} {...props} />
}

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input data-slot="input" className={cn("control", className)} {...props} />
}

export function ErrorMessage({ error }: { error: string }) {
  return error ? <p className="notice notice-error" role="alert"><Flower />{error}</p> : null
}
