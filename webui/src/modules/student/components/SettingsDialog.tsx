import { Gauge, MonitorCog, Moon, Settings2, Sun, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { UserSettings } from "@/shared/types";

const sections = {
  appearance: { label: "外观", icon: Sun },
  chat: { label: "对话与流式", icon: Gauge },
};
type SettingsSection = keyof typeof sections;
const sectionIds = Object.keys(sections) as SettingsSection[];

export function SettingsDialog({ open, settings, onClose, onChange }: {
  open: boolean;
  settings: UserSettings;
  onClose: () => void;
  onChange: (patch: Partial<UserSettings>) => void;
}) {
  const [section, setSection] = useState<SettingsSection>("appearance");
  if (!open) return null;

  return (
    <div className="dialog-backdrop settings-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="settings-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="偏好设置"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <aside className="settings-nav">
          <div className="settings-nav-brand">
            <Settings2 size={19} />
            <span><strong>偏好设置</strong><small>学习空间</small></span>
          </div>
          <nav>
            {sectionIds.map((id) => {
              const { label, icon: Icon } = sections[id];
              return (
                <button key={id} type="button" className={section === id ? "active" : ""} onClick={() => setSection(id)}>
                  <Icon size={16} />
                  <span className="settings-nav-label">{label}</span>
                </button>
              );
            })}
          </nav>
        </aside>
        <div className="settings-content">
          <header>
            <div>
              <strong>{sections[section].label}</strong>
              <p>修改会立即保存，并在下次打开时恢复。</p>
            </div>
            <button className="icon-button" type="button" aria-label="关闭设置" onClick={onClose}><X size={19} /></button>
          </header>
          <div className="settings-scroll">
            {section === "appearance" ? (
              <>
                <SettingGroup title="主题" description="跟随系统，或固定为浅色、深色主题。">
                  <div className="theme-grid">
                    <ThemeButton active={settings.theme === "light"} icon={<Sun size={18} />} label="浅色" onClick={() => onChange({ theme: "light" })} />
                    <ThemeButton active={settings.theme === "dark"} icon={<Moon size={18} />} label="深色" onClick={() => onChange({ theme: "dark" })} />
                    <ThemeButton active={settings.theme === "system"} icon={<MonitorCog size={18} />} label="跟随系统" onClick={() => onChange({ theme: "system" })} />
                  </div>
                </SettingGroup>
                <SettingGroup title="阅读体验" description="调整学习内容字号，并减少非必要的界面动态效果。">
                  <label className="settings-field">
                    <span>回答内容字号<small>仅调整聊天回答、题目和学习内容。</small></span>
                    <select
                      value={settings.content_font_size}
                      onChange={(event) => onChange({ content_font_size: event.target.value as UserSettings["content_font_size"] })}
                    >
                      <option value="small">较小</option>
                      <option value="medium">标准</option>
                      <option value="large">较大</option>
                    </select>
                  </label>
                  <ToggleRow
                    title="减少动态效果"
                    detail="减少侧栏、弹窗与内容出现时的动画。"
                    checked={settings.reduce_motion}
                    onChange={(checked) => onChange({ reduce_motion: checked })}
                  />
                </SettingGroup>
              </>
            ) : (
              <>
                <SettingGroup title="回答呈现" description="控制模型是否进行额外思考，以及实时回答的呈现方式。">
                  <ToggleRow
                    title="启用思考过程"
                    detail="开启后模型会进行更充分推理并显示推理流；关闭后从下一条消息起直接生成教学回答，响应更快。"
                    checked={settings.show_reasoning}
                    onChange={(checked) => onChange({ show_reasoning: checked })}
                  />
                  <label className="settings-field">
                    <span>流式渲染节奏<small>较快更实时，较慢更稳定</small></span>
                    <select
                      value={settings.stream_render_interval_ms}
                      onChange={(event) => onChange({ stream_render_interval_ms: Number(event.target.value) })}
                    >
                      <option value={0}>即时</option>
                      <option value={30}>平衡（30 ms）</option>
                      <option value={80}>平滑（80 ms）</option>
                    </select>
                  </label>
                </SettingGroup>
                <SettingGroup title="快捷操作" description="发送消息后，可以在学习记录中生成练习、标记待复习概念，或导出 Markdown 学习报告。">
                  <div className="settings-note">对话发送：Enter；换行：Shift + Enter</div>
                </SettingGroup>
              </>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

function SettingGroup({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <section className="settings-group">
      <div><h2>{title}</h2><p>{description}</p></div>
      {children}
    </section>
  );
}

function ToggleRow({ title, detail, checked, onChange }: { title: string; detail: string; checked: boolean; onChange: (checked: boolean) => void }) {
  return (
    <label className="settings-toggle-row">
      <span><strong>{title}</strong><small>{detail}</small></span>
      <input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />
    </label>
  );
}

function ThemeButton({ active, icon, label, onClick }: { active: boolean; icon: ReactNode; label: string; onClick: () => void }) {
  return <button type="button" className={active ? "active" : ""} onClick={onClick}>{icon}<span>{label}</span></button>;
}
