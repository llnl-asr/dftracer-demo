/**
 * DFTracer tutorial layout for JupyterLab.
 *
 * One toggle arranges the main area as
 *
 *   +-------------+------------------+
 *   |  Terminal   |                  |
 *   +-------------+     Notebook     |
 *   | DFDashboard |                  |
 *   +-------------+------------------+
 *
 * The three are ordinary JupyterLab panels, so they can still be dragged, resized,
 * maximised or closed. Toggling off closes the terminal and dashboard panes and leaves
 * the notebook (the terminal session keeps running under Running Terminals).
 * The toggle is in the View menu, the command palette and the Launcher.
 */

import { JupyterFrontEnd, JupyterFrontEndPlugin } from '@jupyterlab/application';
import { ICommandPalette, IFrame, MainAreaWidget } from '@jupyterlab/apputils';
import { PageConfig, URLExt } from '@jupyterlab/coreutils';
import { IDocumentManager } from '@jupyterlab/docmanager';
import { ILauncher } from '@jupyterlab/launcher';
import { IMainMenu } from '@jupyterlab/mainmenu';
import { ISettingRegistry } from '@jupyterlab/settingregistry';
import { Widget } from '@lumino/widgets';

const PLUGIN_ID = 'dftracer-layout:plugin';
const COMMAND = 'dftracer:toggle-layout';
const DASHBOARD_ID = 'dftracer-dashboard';
const CATEGORY = 'DFTracer';

interface ISettings {
  openOnStart: boolean;
  notebookPath: string;
  dashboardPath: string;
}

const DEFAULTS: ISettings = {
  openOnStart: false,
  notebookPath: 'dftracer-demo/dftracer-tutorial.ipynb',
  dashboardPath: 'dfdashboard/'
};

function mainWidgets(app: JupyterFrontEnd): Widget[] {
  return Array.from(app.shell.widgets('main'));
}

function createDashboard(url: string): MainAreaWidget<IFrame> {
  const frame = new IFrame({
    sandbox: [
      'allow-scripts',
      'allow-same-origin',
      'allow-forms',
      'allow-popups',
      'allow-downloads',
      'allow-modals'
    ]
  });
  frame.url = url;
  const widget = new MainAreaWidget({ content: frame });
  widget.id = DASHBOARD_ID;
  widget.addClass('dftracer-dashboard');
  widget.title.label = 'DFDashboard';
  widget.title.caption = 'DFDashboard: live view of the traces in ~/dftracer-demo/traces';
  widget.title.closable = true;
  return widget;
}

const plugin: JupyterFrontEndPlugin<void> = {
  id: PLUGIN_ID,
  description: 'Toggle the DFTracer tutorial layout: notebook, terminal and DFDashboard.',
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
    let dashboard: Widget | null = null;
    let busy = false;

    const isActive = (): boolean =>
      !!terminal && !terminal.isDisposed && !!dashboard && !dashboard.isDisposed;

    const changed = (): void => app.commands.notifyCommandChanged(COMMAND);

    // Reuse a terminal that is already open (for example one JupyterLab restored on reload).
    const findTerminal = (): Widget | undefined =>
      mainWidgets(app).find(w => w.id.startsWith('jp-Terminal') && !w.isDisposed);

    async function enable(): Promise<void> {
      const notebook = docManager.openOrReveal(settings.notebookPath);
      if (!notebook) {
        throw new Error(`cannot open ${settings.notebookPath}`);
      }
      await notebook.context.ready;

      terminal = findTerminal() ?? ((await app.commands.execute('terminal:create-new')) as Widget);
      app.shell.add(terminal, 'main', { mode: 'split-left', ref: notebook.id });
      terminal.disposed.connect(changed);

      dashboard = mainWidgets(app).find(w => w.id === DASHBOARD_ID) ?? null;
      if (!dashboard) {
        const url = URLExt.join(PageConfig.getBaseUrl(), settings.dashboardPath);
        dashboard = createDashboard(url);
        dashboard.disposed.connect(changed);
      }
      app.shell.add(dashboard, 'main', { mode: 'split-bottom', ref: terminal.id });

      app.shell.activateById(notebook.id);
    }

    function disable(): void {
      dashboard?.close();
      terminal?.close();
      dashboard = null;
      terminal = null;
    }

    async function toggle(): Promise<void> {
      if (busy) {
        return;
      }
      busy = true;
      try {
        if (isActive()) {
          disable();
        } else {
          await enable();
        }
      } finally {
        busy = false;
        changed();
      }
    }

    app.commands.addCommand(COMMAND, {
      label: 'DFTracer Tutorial Layout',
      caption: 'Notebook on the right, terminal top left, DFDashboard bottom left',
      isToggled: isActive,
      execute: toggle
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
          await toggle();
        }
      })
      .catch(reason => console.error(`${PLUGIN_ID}: ${reason}`));
  }
};

export default plugin;
