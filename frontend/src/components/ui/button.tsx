"use client";

import { Button as ButtonPrimitive } from "@base-ui/react/button";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "group/button inline-flex shrink-0 items-center justify-center rounded-md border bg-clip-padding text-sm font-medium whitespace-nowrap transition-[color,background-color,border-color,transform,box-shadow] duration-[180ms] ease-[cubic-bezier(0.22,1,0.36,1)] outline-none select-none hover:-translate-y-[0.5px] active:translate-y-[0.5px] motion-reduce:hover:translate-y-0 motion-reduce:active:translate-y-0 focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-disabled-bg disabled:text-disabled-fg disabled:border-border [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default:
          "border-transparent bg-primary text-primary-foreground hover:bg-primary-hover",
        outline:
          "border-border-strong bg-surface text-foreground hover:bg-surface-hover aria-expanded:bg-surface-hover",
        secondary:
          "border-transparent bg-surface-muted text-foreground hover:bg-surface-hover aria-expanded:bg-surface-hover",
        ghost:
          "border-transparent text-foreground hover:bg-surface-hover aria-expanded:bg-surface-hover disabled:bg-transparent disabled:border-transparent",
        destructive:
          "bg-risk-high-soft text-risk-high border-risk-high/25 hover:bg-risk-high/15",
        link: "border-transparent text-accent-ink underline-offset-4 hover:underline disabled:bg-transparent disabled:border-transparent",
      },
      size: {
        default: "h-8 gap-1.5 px-3",
        xs: "h-6 gap-1 px-2 text-xs [&_svg:not([class*='size-'])]:size-3",
        sm: "h-7 gap-1 px-2.5 text-[13px] [&_svg:not([class*='size-'])]:size-3.5",
        lg: "h-9 gap-1.5 px-4",
        icon: "size-8",
        "icon-xs": "size-6 [&_svg:not([class*='size-'])]:size-3",
        "icon-sm": "size-7",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

function Button({
  className,
  variant = "default",
  size = "default",
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof buttonVariants>) {
  return (
    <ButtonPrimitive
      data-slot="button"
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  );
}

export { Button, buttonVariants };
