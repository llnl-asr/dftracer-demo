/**
 * DFTracer tutorial layout for JupyterLab.
 *
 * One toggle arranges the main area as
 *
 *   +-------------+------------------+
 *   |             |                  |
 *   |  Terminal   |     Notebook     |
 *   |             |                  |
 *   +-------------+------------------+
 *
 * DFDashboard is not a pane: the notebooks embed it in their cells, opened on the run and view
 * each step needs. It is still in the Launcher for a full-size tab.
 *
 * The notebook is the one in focus when the toggle runs, or the configured one. Both are
 * ordinary JupyterLab panels, so they can still be dragged, resized, maximised or closed.
 * Toggling off closes the terminal pane and leaves the notebook (the terminal session keeps
 * running under Running Terminals). The toggle is in the View menu, the command palette and
 * the Launcher.
 */

import { JupyterFrontEnd, JupyterFrontEndPlugin } from '@jupyterlab/application';
import { ICommandPalette } from '@jupyterlab/apputils';
import { IDocumentManager } from '@jupyterlab/docmanager';
import { ILauncher } from '@jupyterlab/launcher';
import { IMainMenu } from '@jupyterlab/mainmenu';
import { ISettingRegistry } from '@jupyterlab/settingregistry';
import { Widget } from '@lumino/widgets';

const PLUGIN_ID = 'dftracer-layout:plugin';
const COMMAND = 'dftracer:toggle-layout';
const CATEGORY = 'DFTracer';

interface ISettings {
  openOnStart: boolean;
  notebookPath: string;
}

const DEFAULTS: ISettings = {
  openOnStart: false,
  notebookPath: 'dftracer-demo/1-ior-tutorial.ipynb'
};

function mainWidgets(app: JupyterFrontEnd): Widget[] {
  return Array.from(app.shell.widgets('main'));
}

const plugin: JupyterFrontEndPlugin<void> = {
  id: PLUGIN_ID,
  description: 'Toggle the DFTracer tutorial layout: terminal left, notebook right.',
  autoStart: true,
  requires: [IDocumentManager],
  optional: [ICommandPalette, IMainMenu, ILauncher, ISettingRegistry],
  activate: (
    app: JupyterFrontEnd,
    docManager: IDocumentManager,
    palette: ICommandPalette | null,
    mainMenu: IMainMenu | null,
    launcher: ILauncher | null,
    settingRegistry: ISettingRegistry | null
  ) => {
    const settings: ISettings = { ...DEFAULTS };
    let terminal: Widget | null = null;
    let busy = false;

    const isActive = (): boolean => !!terminal && !terminal.isDisposed;

    const changed = (): void => app.commands.notifyCommandChanged(COMMAND);

    // Reuse a terminal that is already open (for example one JupyterLab restored on reload).
    const findTerminal = (): Widget | undefined =>
      mainWidgets(app).find(w => w.id.startsWith('jp-Terminal') && !w.isDisposed);

    // The notebook in focus, else any open notebook: the layout wraps the notebook the user is
    // working in. At start-up, the notebook named in the URL (/lab/tree/...) opens shortly after
    // the layout plugin runs, so wait for it a little before falling back to the default.
    const openNotebook = async (waitMs: number): Promise<Widget | null> => {
      const deadline = Date.now() + waitMs;
      for (;;) {
        const current = app.shell.currentWidget;
        if (current && current.hasClass('jp-NotebookPanel')) {
          return current;
        }
        const any = mainWidgets(app).find(w => w.hasClass('jp-NotebookPanel'));
        if (any) {
          return any;
        }
        if (Date.now() >= deadline) {
          return null;
        }
        await new Promise(resolve => setTimeout(resolve, 250));
      }
    };

    async function enable(waitMs = 0): Promise<void> {
      let notebook = await openNotebook(waitMs);
      if (!notebook) {
        const opened = docManager.openOrReveal(settings.notebookPath);
        if (!opened) {
          throw new Error(`cannot open ${settings.notebookPath}`);
        }
        await opened.context.ready;
        notebook = opened;
      }

      terminal = findTerminal() ?? ((await app.commands.execute('terminal:create-new')) as Widget);
      app.shell.add(terminal, 'main', { mode: 'split-left', ref: notebook.id });
      terminal.disposed.connect(changed);
      // Give the two panes the width: the file browser is one click away on the left.
      (app.shell as unknown as { collapseLeft?: () => void }).collapseLeft?.();

      app.shell.activateById(notebook.id);
    }

    function disable(): void {
      terminal?.close();
      terminal = null;
    }

    async function toggle(waitMs = 0): Promise<void> {
      if (busy) {
        return;
      }
      busy = true;
      try {
        if (isActive()) {
          disable();
        } else {
          await enable(waitMs);
        }
      } finally {
        busy = false;
        changed();
      }
    }

    app.commands.addCommand(COMMAND, {
      label: 'DFTracer Tutorial Layout',
      caption: 'Terminal on the left, notebook on the right',
      isToggled: isActive,
      execute: () => toggle()
    });
    palette?.addItem({ command: COMMAND, category: CATEGORY });
    mainMenu?.viewMenu.addGroup([{ command: COMMAND }], 100);
    launcher?.add({ command: COMMAND, category: CATEGORY, rank: 0 });

    const load = async (): Promise<void> => {
      if (!settingRegistry) {
        return;
      }
      const loaded = await settingRegistry.load(PLUGIN_ID);
      const read = (): void => {
        Object.assign(settings, loaded.composite as Partial<ISettings>);
      };
      read();
      loaded.changed.connect(read);
    };

    Promise.all([app.restored, load()])
      .then(async () => {
        if (settings.openOnStart && !isActive()) {
          await toggle(5000);
        }
      })
      .catch(reason => console.error(`${PLUGIN_ID}: ${reason}`));
  }
};

export default plugin;
