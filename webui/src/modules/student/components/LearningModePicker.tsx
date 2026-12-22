import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Check, ChevronDown, SlidersHorizontal } from "lucide-react";

import type { LearningContext } from "@/shared/types";

const modes = [["explain", "讲解模式"], ["socratic", "引导模式"]] as const;

export function LearningModePicker({ value, onChange }: {
  value: LearningContext["mode"];
  onChange: (mode: (typeof modes)[number][0]) => void;
}) {
  const selected = value === "socratic" ? modes[1] : modes[0];
  return (
    <div className="learning-context-menu">
      <DropdownMenu.Root modal={false}>
        <DropdownMenu.Trigger className="learning-context-menu-trigger" aria-label="选择模式" aria-description={selected[1]}>
          <SlidersHorizontal size={15} aria-hidden="true" />
          <span>{selected[1]}</span>
          <ChevronDown size={14} aria-hidden="true" />
        </DropdownMenu.Trigger>
        <DropdownMenu.Content className="learning-context-menu-panel" side="top" align="end" sideOffset={8}>
          <DropdownMenu.RadioGroup value={selected[0]} aria-label="教学模式">
            {modes.map(([mode, label]) => (
              <DropdownMenu.RadioItem key={mode} value={mode} className="learning-context-menu-option" onSelect={() => onChange(mode)}>
                {label}
                <DropdownMenu.ItemIndicator><Check size={15} aria-hidden="true" /></DropdownMenu.ItemIndicator>
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
        </DropdownMenu.Content>
      </DropdownMenu.Root>
    </div>
  );
}
