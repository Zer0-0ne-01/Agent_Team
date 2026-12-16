import { taskFromJson } from './domain';
import type { Mode, Task } from './domain';
const key = (mode: Mode) => `network-dashboard:${mode}`;
export function readHistory(mode: Mode): Task[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key(mode)) || '[]');
    if (!Array.isArray(value)) return [];
    return value.flatMap((item) => {
      try {
        const task = taskFromJson(item);
        if (mode === 'live' && task.task_id.startsWith('demo-')) return [];
        if (mode === 'demo' && !task.task_id.startsWith('demo-')) return [];
        const input = item.input;
        if (
          input &&
          typeof input.prompt === 'string' &&
          typeof input.scenario_id === 'string' &&
          [15, 30, 60].includes(input.horizon_min)
        )
          task.input = input;
        return [task];
      } catch {
        return [];
      }
    });
  } catch {
    return [];
  }
}
export function saveTask(mode: Mode, task: Task): boolean {
  try {
    const history = readHistory(mode),
      previous = history.find((t) => t.task_id === task.task_id);
    const updated = { ...previous, ...task, input: task.input ?? previous?.input };
    localStorage.setItem(
      key(mode),
      JSON.stringify(
        previous
          ? history.map((item) => (item.task_id === task.task_id ? updated : item))
          : [updated, ...history].slice(0, 100),
      ),
    );
    return true;
  } catch {
    return false;
  }
}
