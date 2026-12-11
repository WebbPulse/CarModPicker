import * as React from 'react';

import {
  Alert,
  AlertDescription,
  AlertTitle,
  ConfirmationAlert,
  ErrorAlert,
  SuccessAlert,
} from '../components/ui/alert';
import {
  Button,
  type ButtonProps,
  Dialog,
  Input,
  Menu,
  MenuItem,
  MenuLabel,
  MenuSeparator,
  Select,
  Spinner,
  type SpinnerProps,
  Tabs,
  ToastProvider,
  useToast,
} from '@webbpulse/ui';
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../components/ui/card';
import { Combobox, type ComboboxOption } from '../components/ui/combobox';
import Pagination from '../components/ui/pagination';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../components/ui/sheet';

const COMBOBOX_OPTIONS: ComboboxOption[] = [
  { value: 'r34', label: 'Nissan Skyline R34' },
  { value: 'rx7', label: 'Mazda RX-7' },
  { value: 'evo', label: 'Mitsubishi Lancer Evo' },
  { value: 'sti', label: 'Subaru WRX STI' },
  { value: 's2k', label: 'Honda S2000' },
];

const NO_RESULTS_OPTIONS: ComboboxOption[] = [];

const BUTTON_VARIANTS: NonNullable<ButtonProps['variant']>[] = [
  'primary',
  'secondary',
  'destructive',
  'outline',
  'ghost',
  'link',
];

const BUTTON_SIZES: NonNullable<ButtonProps['size']>[] = [
  'sm',
  'md',
  'lg',
  'icon',
];

const CHASSIS_OPTIONS = [
  { value: 'r34', label: 'Nissan Skyline R34' },
  { value: 'rx7', label: 'Mazda RX-7' },
  { value: 'evo', label: 'Mitsubishi Evo' },
  { value: 'sti', label: 'Subaru STI' },
];

const SECTION_CLASS =
  'space-y-4 rounded-lg border border-border bg-card p-6 text-card-foreground';

const SPINNER_SIZES: NonNullable<SpinnerProps['size']>[] = ['sm', 'md', 'lg'];

/**
 * Internal gallery rendering every shared UI component in one place, as a
 * visual reference while building.
 *
 * @returns The component gallery page wrapped in a toast provider.
 */
export default function KitchenSink() {
  return (
    <ToastProvider>
      <KitchenSinkContent />
    </ToastProvider>
  );
}

/**
 * The gallery body, rendered inside {@link ToastProvider} so it can fire
 * toasts.
 *
 * @returns The component gallery sections.
 */
function KitchenSinkContent() {
  const toast = useToast();
  const [comboboxValue, setComboboxValue] = React.useState<string>('rx7');
  const [emptyComboboxValue, setEmptyComboboxValue] =
    React.useState<string>('');
  const [paginationPage, setPaginationPage] = React.useState<number>(7);

  React.useEffect(() => {
    const id = toast.show('Sample toast', { duration: Infinity });
    return () => toast.dismiss(id);
  }, [toast]);

  return (
    <main className="bg-background text-foreground min-h-screen p-8 space-y-12">
      <header className="space-y-2">
        <h1 className="text-3xl font-bold tracking-tight">
          UI Primitives Kitchen Sink
        </h1>
        <p className="text-sm text-muted-foreground">
          Dev-only canvas for visual regression. Every primitive in every state.
        </p>
      </header>

      <section data-testid="section-button" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Button</h2>
        <div className="space-y-3">
          {BUTTON_VARIANTS.map((variant) => (
            <div
              key={variant}
              className="flex flex-wrap items-center gap-3"
              data-variant={variant}
            >
              <span className="w-24 text-xs uppercase tracking-wide text-muted-foreground">
                {variant}
              </span>
              {BUTTON_SIZES.map((size) => (
                <Button key={size} variant={variant} size={size}>
                  {size === 'icon' ? '+' : `${variant} / ${size}`}
                </Button>
              ))}
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-3">
            <span className="w-24 text-xs uppercase tracking-wide text-muted-foreground">
              states
            </span>
            <Button disabled>Disabled</Button>
            <Button variant="secondary" disabled>
              Disabled
            </Button>
            <Button loading>Loading</Button>
            <Button variant="destructive" loading>
              Submitting
            </Button>
          </div>
        </div>
      </section>

      <section data-testid="section-input" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Input</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <label className="space-y-2 text-sm">
            <span className="font-medium">Default</span>
            <Input placeholder="Enter your name" defaultValue="Jane Driver" />
            <span className="block text-xs text-muted-foreground">
              Helper text — describes the field.
            </span>
          </label>
          <label className="space-y-2 text-sm">
            <span className="font-medium">Focused</span>
            <Input
              placeholder="This input has autoFocus"
              autoFocus
              defaultValue="Focused input"
            />
            <span className="block text-xs text-muted-foreground">
              Receives focus on mount.
            </span>
          </label>
          <label className="space-y-2 text-sm">
            <span className="font-medium">Disabled</span>
            <Input
              placeholder="Cannot edit"
              disabled
              defaultValue="Read only"
            />
            <span className="block text-xs text-muted-foreground">
              Field is disabled.
            </span>
          </label>
          <label className="space-y-2 text-sm">
            <span className="font-medium">Error</span>
            <Input
              placeholder="Invalid value"
              aria-invalid="true"
              defaultValue="not-an-email"
            />
            <span className="block text-xs text-destructive">
              Email is not formatted correctly.
            </span>
          </label>
        </div>
      </section>

      <section data-testid="section-select" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Select</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <span className="text-sm font-medium">Empty</span>
            <Select
              aria-label="Chassis"
              placeholder="Pick a chassis"
              options={CHASSIS_OPTIONS}
            />
          </div>
          <div className="space-y-2">
            <span className="text-sm font-medium">With value</span>
            <Select
              aria-label="Chassis with value"
              defaultValue="rx7"
              options={CHASSIS_OPTIONS}
            />
          </div>
          <div className="space-y-2">
            <span className="text-sm font-medium">Disabled</span>
            <Select
              aria-label="Disabled chassis"
              placeholder="Pick a chassis"
              disabled
              options={CHASSIS_OPTIONS}
            />
          </div>
        </div>
      </section>

      <section data-testid="section-combobox" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Combobox</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <span className="text-sm font-medium">With selection</span>
            <Combobox
              options={COMBOBOX_OPTIONS}
              value={comboboxValue}
              onChange={setComboboxValue}
              placeholder="Search a chassis…"
              searchPlaceholder="Search chassis…"
            />
          </div>
          <div className="space-y-2">
            <span className="text-sm font-medium">No results state</span>
            <Combobox
              options={NO_RESULTS_OPTIONS}
              value={emptyComboboxValue}
              onChange={setEmptyComboboxValue}
              placeholder="No options available"
              emptyMessage="No results found."
            />
            <p className="text-xs text-muted-foreground">
              Empty option list — combobox shows the empty message when opened.
            </p>
          </div>
        </div>
      </section>

      <section data-testid="section-tabs" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Tabs</h2>
        <Tabs
          label="Build sections"
          defaultValue="overview"
          className="w-full"
          tabs={[
            {
              value: 'overview',
              label: 'Overview',
              content: (
                <p className="text-sm text-muted-foreground">
                  Overview tab content — high-level summary lives here.
                </p>
              ),
            },
            {
              value: 'parts',
              label: 'Parts',
              count: 12,
              content: (
                <p className="text-sm text-muted-foreground">
                  Parts tab content — list of parts goes here.
                </p>
              ),
            },
            {
              value: 'locked',
              label: 'Locked',
              disabled: true,
              content: (
                <p className="text-sm text-muted-foreground">
                  Locked content (this trigger is disabled).
                </p>
              ),
            },
          ]}
        />
      </section>

      <section data-testid="section-dialog" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Dialog</h2>
        <div className="flex">
          <Dialog
            trigger={<Button variant="outline">Open dialog</Button>}
            title="Confirm build delete"
            description="This action cannot be undone. The build list and all its parts will be permanently removed."
            footer={
              <>
                <Button variant="outline">Cancel</Button>
                <Button variant="destructive">Delete</Button>
              </>
            }
          />
        </div>
      </section>

      <section data-testid="section-dropdown-menu" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Menu</h2>
        <div className="flex">
          <Menu
            label="Account"
            align="start"
            trigger={<Button variant="outline">Open menu</Button>}
          >
            <MenuLabel>My Account</MenuLabel>
            <MenuSeparator />
            <MenuItem>Profile</MenuItem>
            <MenuItem>Billing</MenuItem>
            <MenuItem disabled>API tokens</MenuItem>
            <MenuSeparator />
            <MenuItem destructive>Log out</MenuItem>
          </Menu>
        </div>
      </section>

      <section data-testid="section-sheet" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Sheet</h2>
        <p className="text-sm text-muted-foreground">
          Sheet rendered open on the right side via <code>defaultOpen</code>.
        </p>
        <Sheet defaultOpen modal={false}>
          <SheetContent side="right">
            <SheetHeader>
              <SheetTitle>Filter parts</SheetTitle>
              <SheetDescription>
                Narrow your search by manufacturer, category, or price.
              </SheetDescription>
            </SheetHeader>
            <div className="mt-6 space-y-4">
              <label className="block space-y-2 text-sm">
                <span className="font-medium">Manufacturer</span>
                <Input placeholder="e.g. HKS" />
              </label>
              <label className="block space-y-2 text-sm">
                <span className="font-medium">Max price</span>
                <Input type="number" placeholder="0" defaultValue={1500} />
              </label>
              <Button className="w-full">Apply filters</Button>
            </div>
          </SheetContent>
        </Sheet>
      </section>

      <section data-testid="section-toast" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Toast</h2>
        <p className="text-sm text-muted-foreground">
          A persistent toast is fired on mount via <code>useEffect</code>; the
          buttons below fire more for interactive testing.
        </p>
        <div className="flex flex-wrap gap-3">
          <Button
            onClick={() => {
              toast.show('Build saved', {
                description: 'Your build is now public.',
              });
            }}
          >
            Fire success toast
          </Button>
          <Button
            variant="destructive"
            onClick={() => {
              toast.error('Save failed', {
                description: 'Could not reach the server.',
              });
            }}
          >
            Fire error toast
          </Button>
        </div>
      </section>

      <section data-testid="section-card" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Card</h2>
        <div className="grid gap-4 md:grid-cols-2">
          <Card padding="none">
            <CardHeader>
              <CardTitle>Build summary</CardTitle>
              <CardDescription>R34 Skyline — street build</CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-sm text-muted-foreground">
                12 parts across 3 phases. Engine, suspension, and aero in
                progress.
              </p>
            </CardContent>
            <CardFooter>
              <Button variant="outline" size="sm">
                View build
              </Button>
            </CardFooter>
          </Card>
          <Card>
            <p className="text-sm">
              Default card with <code>padding="md"</code>. Inline content lives
              directly inside, no header/footer slots required.
            </p>
          </Card>
        </div>
      </section>

      <section data-testid="section-alert" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Alert</h2>
        <div className="space-y-3">
          <Alert>
            <AlertTitle>Heads up</AlertTitle>
            <AlertDescription>
              Default alert variant — neutral information.
            </AlertDescription>
          </Alert>
          <Alert variant="destructive">
            <AlertTitle>Error</AlertTitle>
            <AlertDescription>
              Destructive alert variant — irreversible failures.
            </AlertDescription>
          </Alert>
          <Alert variant="success">
            <AlertTitle>Saved</AlertTitle>
            <AlertDescription>
              Success alert variant — positive outcomes.
            </AlertDescription>
          </Alert>
          <ErrorAlert message="ErrorAlert wrapper — single message prop." />
          <ConfirmationAlert message="ConfirmationAlert wrapper — single message prop." />
          <SuccessAlert message="SuccessAlert wrapper — single message prop." />
        </div>
      </section>

      <section data-testid="section-spinner" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Spinner</h2>
        <div className="flex flex-wrap items-end gap-6">
          {SPINNER_SIZES.map((size) => (
            <div key={size} className="flex flex-col items-center gap-2">
              <Spinner size={size} />
              <span className="text-xs uppercase tracking-wide text-muted-foreground">
                {size}
              </span>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-6 pt-2">
          <Spinner size="md" label="Loading parts…" showLabel />
          <div className="flex items-center gap-2 text-sm">
            <Spinner size="sm" /> inline next to text
          </div>
        </div>
      </section>

      <section data-testid="section-pagination" className={SECTION_CLASS}>
        <h2 className="text-xl font-semibold tracking-tight">Pagination</h2>
        <Pagination
          currentPage={paginationPage}
          totalPages={20}
          itemsPerPage={20}
          totalItems={400}
          onPageChange={setPaginationPage}
        />
      </section>
    </main>
  );
}
