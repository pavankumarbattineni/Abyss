"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { toast } from "sonner";
import { z } from "zod";

import {
  Button,
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  FormError,
  Input,
  Label,
} from "@/components/ui";
import { getApiErrorMessage } from "@/lib/utils";
import { mcpService } from "@/services";

const mcpConnectionSchema = z.object({
  name: z.string().min(1, "Name is required"),
  url: z.string().url("Enter a valid URL"),
  // Optional: public MCP servers need no key.
  api_key: z.string().trim(),
});

type McpConnectionFormValues = z.infer<typeof mcpConnectionSchema>;

interface AddServerDialogProps {
  trigger?: React.ReactNode;
}

export function AddServerDialog({ trigger }: AddServerDialogProps) {
  const [open, setOpen] = useState<boolean>(false);
  const queryClient = useQueryClient();

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<McpConnectionFormValues>({
    resolver: zodResolver(mcpConnectionSchema),
    defaultValues: { name: "", url: "", api_key: "" },
  });

  const { mutate, isPending } = useMutation({
    mutationFn: (values: McpConnectionFormValues) =>
      mcpService.createConnection({ ...values, transport: "streamable_http" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["mcp-connections"] });
      queryClient.invalidateQueries({ queryKey: ["agent-tools"] });
      toast.success("Connector added");
      reset();
      setOpen(false);
    },
    onError: (error) => {
      toast.error(getApiErrorMessage(error, "Failed to add connector. Please try again."));
    },
  });

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        {trigger ?? (
          <Button size="sm">
            <Plus className="size-4" />
            Add connector
          </Button>
        )}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add connector</DialogTitle>
        </DialogHeader>
        <form
          className="flex flex-col gap-4"
          onSubmit={handleSubmit((values) => mutate(values))}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="name">Name</Label>
            <Input id="name" placeholder="my-mcp-server" {...register("name")} />
            <FormError message={errors.name?.message} />
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="url">URL</Label>
            <Input
              id="url"
              placeholder="https://api.example.com/mcp"
              {...register("url")}
            />
            <FormError message={errors.url?.message} />
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="api_key">
              API key <span className="font-normal text-muted-foreground">(optional)</span>
            </Label>
            <Input
              id="api_key"
              type="password"
              placeholder="Paste your API key"
              aria-describedby="api_key_hint"
              {...register("api_key")}
            />
            <p id="api_key_hint" className="text-xs text-muted-foreground">
              Leave empty for public servers that don&apos;t need a key.
            </p>
            <FormError message={errors.api_key?.message} />
          </div>

          <DialogFooter>
            <Button type="submit" loading={isPending}>
              Save server
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
