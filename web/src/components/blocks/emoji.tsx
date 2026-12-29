"use client";

import { Smile, SmilePlus } from "lucide-react";
import { useState, type RefObject } from "react";
import { EMOJI } from "@/lib/emoji";
import { cn } from "@/lib/utils";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

const CELL = "grid size-9 place-items-center rounded-lg text-[21px] leading-none outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring";

/** Nút mặt cười trong ô nhập: chọn được nhiều emoji liền nhau, đóng lại thì con trỏ về ô nhập. */
export function EmojiButton({ onPick, field, className }: { onPick: (emoji: string) => void; field: RefObject<HTMLTextAreaElement | null>; className?: string }) {
  return (
    <Popover>
      <PopoverTrigger aria-label="Chèn emoji" title="Emoji (gõ :)) cũng được)"
                      className={cn("grid size-7 place-items-center rounded-full text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-popup-open:text-primary", className)}>
        <Smile className="size-5" />
      </PopoverTrigger>
      <PopoverContent side="top" align="end" sideOffset={8} finalFocus={field} className="w-auto" aria-label="Chọn emoji">
        <div className="grid grid-cols-8 gap-0.5">
          {EMOJI.map((e) => <button key={e} type="button" className={CELL} onClick={() => onPick(e)} aria-label={`Chèn ${e}`}>{e}</button>)}
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** Thả cảm xúc ngay cạnh tin: rê chuột vào tin là thấy. Danh sách do server quyết. */
export function ReactButton({ choices, onPick }: { choices: string[]; onPick: (emoji: string) => void }) {
  const [open, setOpen] = useState(false);
  if (!choices.length) return null;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger aria-label="Thả cảm xúc" title="Thả cảm xúc"
                      className="grid size-6 shrink-0 place-items-center rounded-md text-muted-foreground opacity-0 outline-none group-hover:opacity-100 hover:bg-foreground/10 focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring data-popup-open:opacity-100">
        <SmilePlus className="size-4" />
      </PopoverTrigger>
      <PopoverContent side="top" className="w-auto flex-row gap-0.5 rounded-full p-1" aria-label="Chọn cảm xúc">
        {choices.map((e) => (
          <button key={e} type="button" className={cn(CELL, "rounded-full")} aria-label={`Thả ${e}`} onClick={() => {
            setOpen(false);
            onPick(e);
          }}>{e}</button>
        ))}
      </PopoverContent>
    </Popover>
  );
}
