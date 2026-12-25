[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName Accessibility
$AE = [System.Windows.Automation.AutomationElement]
Add-Type -AssemblyName WindowsBase
Add-Type -ReferencedAssemblies 'Accessibility' -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using Accessibility;
public static class SundayUiForeground {
    [StructLayout(LayoutKind.Sequential)] struct Point { public int x; public int y; }
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr hwnd, uint flags);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point p);
    [DllImport("oleacc.dll")] static extern int AccessibleObjectFromPoint(Point p,
        [MarshalAs(UnmanagedType.Interface)] out IAccessible obj, [MarshalAs(UnmanagedType.Struct)] out object child);
    [DllImport("oleacc.dll")] static extern int WindowFromAccessibleObject(
        [MarshalAs(UnmanagedType.Interface)] IAccessible obj, out IntPtr hwnd);
    const int TextRole = 0x2a, Focusable = 0x00100000, Focused = 4;
    const int Unsafe = 0x20000000 | 0x00010000 | 0x00008000 | 0x40 | 1;

    static bool ExcludedSearchLabel(string label) {
        return Regex.IsMatch(label??"", @"\b(address|omnibox|url|location|adresse|direcci[oó]n|password|login|comment|message|payment)\b|find in page|\u5730\u5740|\u7f51\u5740|\u7db2\u5740|\u4f4d\u5740|\u9875\u9762\u4e2d\u67e5\u627e|\u5bc6\u7801|\u767b\u5f55|\u8bc4\u8bba|\u79c1\u4fe1|\u652f\u4ed8", RegexOptions.IgnoreCase);
    }
    public static bool IsDocumentSearchLabel(string label) {
        if (String.IsNullOrWhiteSpace(label) || ExcludedSearchLabel(label)) return false;
        return Regex.IsMatch(label, @"search|\u641c\u7d22|\u641c\u5c0b|\u641c\u5bfb|\u67e5\u627e|\u68c0\u7d22", RegexOptions.IgnoreCase);
    }
    // Some embedded providers expose the edit only through Windows Active Accessibility.
    // Use the actual clicked control, not an adjacent field inferred from words.
    public static string SetLegacyEdit(IntPtr root, int x, int y, string text) {
        if (GetForegroundWindow()!=root) return "blocked";
        var p = new Point {x=x,y=y};
        if (GetAncestor(WindowFromPoint(p), 2)!=root) return "missing";
        IAccessible a; object child;
        if (AccessibleObjectFromPoint(p,out a,out child)!=0 || a==null) return "missing";
        IntPtr owner;
        if (WindowFromAccessibleObject(a,out owner)!=0 || GetAncestor(owner,2)!=root) return "missing";
        int role,state;
        try {
            role = Convert.ToInt32(a.get_accRole(child));
            state = Convert.ToInt32(a.get_accState(child));
        } catch (COMException) { return "missing"; }
        if (role!=TextRole || (state&Focusable)==0) return "missing";
        if ((state&Unsafe)!=0) return (state&0x20000000)!=0 ? "secure" : "blocked";
            try {
                if ((state&Focused)==0) a.accSelect(1,child);
                state=Convert.ToInt32(a.get_accState(child));
                if (GetForegroundWindow()!=root || (state&Focused)==0 || (state&Unsafe)!=0) return "blocked";
            } catch (COMException) { return "blocked"; }
            try {
                if (String.Equals(a.get_accValue(child),text,StringComparison.Ordinal) &&
                    GetForegroundWindow()==root &&
                    (Convert.ToInt32(a.get_accState(child))&(Focused|Unsafe))==Focused)
                    return "verified";
                a.set_accValue(child,text);
                if (!String.Equals(a.get_accValue(child),text,StringComparison.Ordinal)) System.Threading.Thread.Sleep(55);
                if (GetForegroundWindow()==root && (Convert.ToInt32(a.get_accState(child))&Unsafe)==0 &&
                    String.Equals(a.get_accValue(child),text,StringComparison.Ordinal)) {
                    if ((Convert.ToInt32(a.get_accState(child))&Focused)==0) a.accSelect(1,child);
                    if (GetForegroundWindow()==root && (Convert.ToInt32(a.get_accState(child))&(Focused|Unsafe))==Focused)
                        return "verified";
                }
            } catch (COMException) { }
            // The provider might have changed the value despite an error. Never
            // type it again until a fresh desktop observation resolves it.
            return "uncertain";
    }
}
'@

# Observe only the selected window. Events carry counters, never values.
Add-Type -ReferencedAssemblies @($AE.Assembly.Location, [System.Windows.Automation.AutomationProperty].Assembly.Location, [System.Windows.Rect].Assembly.Location) -TypeDefinition @'
using System;
using System.Threading;
using System.Collections.Generic;
using System.Windows.Automation;
public sealed class SundayUiWatch : IDisposable {
    readonly AutomationElement root;
    readonly StructureChangedEventHandler structure;
    readonly AutomationPropertyChangedEventHandler property;
    long sequence;
    readonly object gate = new object();
    readonly HashSet<string> removed = new HashSet<string>();
    bool invalidateAll;
    volatile bool structureAdded, propertyAdded;
    readonly ManualResetEvent stopped = new ManualResetEvent(false);
    public string[] DrainRemoved() {
        lock (gate) {
            string[] result;
            if (invalidateAll) result = new string[] { "*" };
            else { result = new string[removed.Count]; removed.CopyTo(result); }
            removed.Clear(); invalidateAll = false;
            return result;
        }
    }
    void Changed(object sender, StructureChangedEventArgs args) {
        lock (gate) {
            if (args.StructureChangeType == StructureChangeType.ChildRemoved) {
                try {
                    int[] id = args.GetRuntimeId();
                    if (id == null || id.Length == 0 || removed.Count >= 1024) invalidateAll = true;
                    else removed.Add(String.Join(",", id));
                } catch { invalidateAll = true; }
            } else if (args.StructureChangeType != StructureChangeType.ChildAdded &&
                       args.StructureChangeType != StructureChangeType.ChildrenReordered) invalidateAll = true;
            Interlocked.Increment(ref sequence);
        }
    }
    public bool Complete { get { return structureAdded && propertyAdded; } }
    public long Sequence { get { return Interlocked.Read(ref sequence); } }
    public SundayUiWatch(AutomationElement element) {
        root = element;
        structure = Changed;
        property = (sender, args) => Interlocked.Increment(ref sequence);
        // UIA registration can block independently of enumeration. Never make
        // a model observation depend on a provider accepting notifications.
        var thread = new Thread(Run);
        thread.IsBackground = true;
        thread.SetApartmentState(ApartmentState.MTA);
        thread.Start();
    }
    void Run() {
        try {
            Automation.AddStructureChangedEventHandler(root, TreeScope.Subtree, structure);
            structureAdded = true;
            if (stopped.WaitOne(0)) return;
            Automation.AddAutomationPropertyChangedEventHandler(root, TreeScope.Subtree, property,
                AutomationElement.NameProperty, AutomationElement.BoundingRectangleProperty,
                AutomationElement.IsEnabledProperty, AutomationElement.IsOffscreenProperty,
                AutomationElement.HasKeyboardFocusProperty, AutomationElement.IsPasswordProperty);
            propertyAdded = true;
            stopped.WaitOne();
        } catch {} finally {
            if (structureAdded) { try { Automation.RemoveStructureChangedEventHandler(root, structure); } catch {} }
            if (propertyAdded) { try { Automation.RemoveAutomationPropertyChangedEventHandler(root, property); } catch {} }
            structureAdded = propertyAdded = false;
        }
    }
    public void Dispose() { stopped.Set(); }

}
'@
# Per-window maps, ref namespace randomized across helper restarts.
$script:windows = @{}
$script:windowGenerations = @{}
$script:retiredGenerations = @{}
$script:generationWindows = @{}
$script:refs = @{}
$script:secureRefs = @{}
$script:snapshotHwnd = 0
$script:nextRef = 0
$script:refStart = [long]([BitConverter]::ToUInt64([guid]::NewGuid().ToByteArray(),0) % 8000000000000000) + 1000000000000000
$script:lastScrollQueryHwnd = 0
$script:lastInvokeQueryHwnd = 0
$script:snapshotId = 0
$script:nextSnapshotId = 0

function Runtime-Key($element, [bool]$cached = $false) {
    if ($cached) {
        try {
            $rid = $element.GetCachedPropertyValue($AE::RuntimeIdProperty)
            if (($rid -is [int[]] -or $rid -is [object[]]) -and $rid.Length -gt 0) { return ($rid -join ',') }
        } catch {}
    }
    try {
        $rid = $element.GetRuntimeId()
        if ($null -ne $rid -and $rid.Length -gt 0) { return ($rid -join ',') }
    } catch {}
    return ''
}
function Window-Key($element) {
    try {
        $pidValue = $element.Current.ProcessId
        $start = [System.Diagnostics.Process]::GetProcessById($pidValue).StartTime.ToUniversalTime().Ticks
        $runtime = Runtime-Key $element
        if ($runtime) { return "$pidValue/$start/$runtime" }
    } catch {}
    return ''
}
function Drop-Window($key) {
    $state = $script:windows[$key]
    if ($null -ne $state -and $null -ne $state.watch) { $state.watch.Dispose() }
    $script:windows.Remove($key)
}
function Select-WindowState($hwnd, $el, [string]$generation) {
    $key = [string]$hwnd
    $current = [string]$script:windowGenerations[$key]
    if ($generation -and $script:retiredGenerations.ContainsKey($generation)) { throw "stale_window_generation" }
    if ($generation -and $script:generationWindows.ContainsKey($generation) -and $script:generationWindows[$generation] -ne $key) {
        throw "window_generation_mismatch"
    }
    if ($generation -ne $current) {
        # A bare-HWND call cannot replace a host-bound generation. A new host
        # generation permanently retires the old one, even if UIA's root ID repeats.
        if (!$generation -and $current) { throw "window_generation_required" }
        if ($current) { $script:retiredGenerations[$current] = $true }
        Drop-Window $key
        $script:windowGenerations[$key] = $generation
        if ($generation) { $script:generationWindows[$generation] = $key }
    }
    $identity = Window-Key $el
    $state = $script:windows[$key]
    if ($null -ne $state -and (!$identity -or $state.identity -ne $identity -or $state.generation -ne $generation)) {
        Drop-Window $key
        $state = $null
    }
    if ($null -eq $state) {
        if ($script:windows.Count -ge 8) {
            $old = $script:windows.GetEnumerator() | Sort-Object { $_.Value.used } | Select-Object -First 1
            Drop-Window $old.Key
        }
        $watch = $null
        try { $watch = New-Object SundayUiWatch($el) } catch {}
        $state = @{ identity=$identity; generation=$generation; epoch=[guid]::NewGuid().ToString('N'); refs=@{}; secure=@{}; identities=@{};
                    snapshot=0; used=0; watch=$watch; version=0 }
        $script:windows[$key] = $state
    }
    return $state
}

function Build-Cache {
    $cache = New-Object System.Windows.Automation.CacheRequest
    $cache.TreeFilter = [System.Windows.Automation.Condition]::TrueCondition
    foreach ($prop in @(
        $AE::NameProperty, $AE::ControlTypeProperty, $AE::ClassNameProperty,
        $AE::BoundingRectangleProperty, $AE::IsEnabledProperty,
        $AE::IsOffscreenProperty, $AE::AutomationIdProperty,
        $AE::IsKeyboardFocusableProperty, $AE::IsPasswordProperty,
        $AE::HasKeyboardFocusProperty, $AE::RuntimeIdProperty
    )) { [void]$cache.Add($prop) }
    return $cache
}

function Reply($obj) {
    [Console]::Out.WriteLine(($obj | ConvertTo-Json -Compress -Depth 8))
    [Console]::Out.Flush()
}

function Get-NodeRect($element) {
    $r = $element.Current.BoundingRectangle
    if ([double]::IsInfinity($r.X) -or [double]::IsNaN($r.X)) {
        return @(0, 0, 0, 0)
    }
    return @([int]$r.X, [int]$r.Y, [int]$r.Width, [int]$r.Height)
}

# Page semantics come from the foreground browser's Document subtree, not its toolbar.
function Test-PageAncestor($element, [IntPtr]$handle) {
    $node = $element
    $withinDocument = $false
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    for ($depth = 0; $depth -lt 30 -and $null -ne $node; $depth++) {
        if ($node.Current.IsOffscreen) { return $false }
        if ($node.Current.ControlType -eq [System.Windows.Automation.ControlType]::Document) {
            $withinDocument = $true
        }
        if ($node.Current.NativeWindowHandle -eq $handle.ToInt32()) {
            return $withinDocument
        }
        $node = $walker.GetParent($node)
    }
    return $false
}

function Sync-Removed($state) {
    if ($null -eq $state.watch) { return }
    foreach ($removedKey in $state.watch.DrainRemoved()) {
        if ($removedKey -eq '*') {
            $state.identities.Clear(); $state.refs.Clear(); $state.secure.Clear(); break
        }
        $ref = $state.identities[$removedKey]
        if ($ref) { $state.refs.Remove($ref); $state.secure.Remove($ref) }
        $state.identities.Remove($removedKey)
    }
}
function Find-Ref($ref) {
    $hwnd = $script:snapshotHwnd
    if ($null -ne $req.hwnd) { $hwnd = [long]$req.hwnd }
    $state = $script:windows[[string]$hwnd]
    if ($null -eq $state -or [string]$req.generation -cne [string]$state.generation) { return $null }
    Sync-Removed $state
    if (!$state.refs.ContainsKey($ref)) { return $null }
    try {
        $root = $AE::FromHandle([IntPtr]$hwnd)
        if (!$state.identity -or (Window-Key $root) -ne $state.identity) { return $null }
        $script:refs = $state.refs
        $script:secureRefs = $state.secure
        $script:snapshotHwnd = $hwnd
        $script:snapshotId = $state.snapshot
        return $state.refs[$ref]
    } catch { return $null }
}

# Resolve scroll ownership exclusively beneath the selected HWND. Global ElementFromPoint
# would hit a covering application's UI. A ref is stronger than geometric selection.
function Get-OwnScrollPattern($node, $horizontal) {
    $pat = $null
    if (!$node.TryGetCurrentPattern([System.Windows.Automation.ScrollPattern]::Pattern, [ref]$pat)) { return $null }
    $state = $pat.Current
    if (($horizontal -and $state.HorizontallyScrollable) -or (!$horizontal -and $state.VerticallyScrollable)) { return $pat }
    return $null
}
function Test-AncestorOrSelf($parent, $child, $root) {
    $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
    $node = $child
    while ($null -ne $node) {
        if ([System.Windows.Automation.Automation]::Compare($parent, $node)) { return $true }
        if ([System.Windows.Automation.Automation]::Compare($root, $node)) { break }
        $node = $walker.GetParent($node)
    }
    return $false
}
# Resolve a coordinate-based primary click only when the target window exposes
# one unambiguous InvokePattern control there. Never use global hit testing.
function Find-OwnInvoke($req, [ref]$empty) {
    $empty.Value = $false
    $root = $AE::FromHandle([IntPtr][long]$req.hwnd)
    if ($null -eq $root) { return $null }
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::IsInvokePatternAvailableProperty, $true)
    $matches = @()
    foreach ($node in $root.FindAll([System.Windows.Automation.TreeScope]::Subtree, $cond)) {
        $c = $node.Current
        $r = $c.BoundingRectangle
        if ($c.IsOffscreen -or $r.IsEmpty -or !$r.Contains([double]$req.x, [double]$req.y)) { continue }
        $matches += @{ node=$node; area=$r.Width*$r.Height }
    }
    if (!$matches.Count) {
        $empty.Value = $true
        return $null
    }
    # A deepest match must lie below every other match. Overlapping siblings
    # cannot be disambiguated from approximate provider bounds alone.
    foreach ($candidate in @($matches | Sort-Object { $_.area })) {
        $inner = $true
        foreach ($other in $matches) {
            if (![object]::ReferenceEquals($other, $candidate) -and !(Test-AncestorOrSelf $other.node $candidate.node $root)) { $inner=$false; break }
        }
        if (!$inner) { continue }
        $node = $candidate.node
        if (!(Test-AncestorOrSelf $root $node $root)) { return $null }
        $c = $node.Current
        if (!$c.IsEnabled -or $c.IsOffscreen -or !$c.BoundingRectangle.Contains([double]$req.x, [double]$req.y)) { return $null }
        $pat = $null
        if ($node.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pat)) { return $pat }
        return $null
    }
    return $null
}
function Find-OwnScroll($req, $horizontal) {
    $root = $AE::FromHandle([IntPtr][long]$req.hwnd)
    if ($null -eq $root) { return $null }
    if ($req.ref) {
        $node = Find-Ref ([string]$req.ref)
        if ($null -eq $node) { throw "stale_ref" }
        $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
        while ($null -ne $node) {
            $pat = Get-OwnScrollPattern $node $horizontal
            if ($null -ne $pat) { return $pat }
            if ([System.Windows.Automation.Automation]::Compare($root, $node)) { break }
            $node = $walker.GetParent($node)
        }
        return $null
    }
    $cond = New-Object System.Windows.Automation.PropertyCondition($AE::IsScrollPatternAvailableProperty, $true)
    $all = $root.FindAll([System.Windows.Automation.TreeScope]::Subtree, $cond)
    $matches = @()
    foreach ($node in $all) {
        $r = $node.Current.BoundingRectangle
        if ($r.IsEmpty -or !$r.Contains([double]$req.x, [double]$req.y)) { continue }
        $pat = Get-OwnScrollPattern $node $horizontal
        if ($null -ne $pat) { $matches += @{ node=$node; pattern=$pat; area=$r.Width*$r.Height } }
    }
    if (!$matches.Count) { return $null }
    # Ancestor chains give the actual inner scroll view; unrelated overlapping regions
    # do not establish a unique target. Explicit refs can select one of those regions.
    foreach ($candidate in @($matches | Sort-Object { $_.area })) {
        $inner = $true
        foreach ($other in $matches) {
            if (![object]::ReferenceEquals($other, $candidate) -and !(Test-AncestorOrSelf $other.node $candidate.node $root)) { $inner=$false; break }
        }
        if ($inner) { return $candidate.pattern }
    }
    return $null
}
function Get-ScrollPercent($pattern, $horizontal) {
    if ($horizontal) { return [double]$pattern.Current.HorizontalScrollPercent }
    return [double]$pattern.Current.VerticalScrollPercent
}

[Console]::Out.WriteLine('{"ok":true,"data":{"ready":true}}')
[Console]::Out.Flush()

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if ($line -eq "") { continue }
    if ($line -eq "exit") { break }

    try {
        $req = $line | ConvertFrom-Json
        switch ($req.op) {
            "forget_windows" {
                foreach ($key in @($script:windows.Keys)) { Drop-Window $key }
                foreach ($generation in @($script:windowGenerations.Values)) {
                    if ($generation) { $script:retiredGenerations[$generation] = $true }
                }
                $script:windowGenerations.Clear()
                $script:refs = @{}
                $script:secureRefs = @{}
                $script:snapshotHwnd = 0
                Reply @{ ok = $true; data = @{ forgotten = $true } }
            }
            "ping" {
                Reply @{ ok = $true; data = @{ pong = $true; snapshot = $script:snapshotId } }
            }
            "focused" {
                $focused = $AE::FocusedElement
                if ($null -eq $focused) { Reply @{ ok = $true; data = @{} }; break }
                $item = $focused.Current
                Reply @{ ok = $true; data = @{
                    role = $item.ControlType.ProgrammaticName -replace "ControlType\.", ""
                    secure = [bool]$item.IsPassword
                }}
            }
            "focused_web_edit" {
                $handle = [IntPtr][long]$req.hwnd
                if ($handle -eq [IntPtr]::Zero -or [SundayUiForeground]::GetForegroundWindow() -ne $handle) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $focus = $AE::FocusedElement
                if ($null -eq $focus) { Reply @{ ok = $true; data = @{} }; break }
                $item = $focus.Current
                if ($item.ControlType -ne [System.Windows.Automation.ControlType]::Edit -or $item.IsPassword -or
                    -not $item.HasKeyboardFocus -or -not $item.IsEnabled -or $item.IsOffscreen -or
                    $item.BoundingRectangle.IsEmpty) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
                $parent=$focus; $withinWindow=$false; $withinDocument=$false
                for($level=0; $level -lt 24 -and $null -ne $parent; $level++) {
                    $ancestor=$parent.Current
                    if($ancestor.ControlType -eq [System.Windows.Automation.ControlType]::Document){$withinDocument=$true}
                    if($ancestor.NativeWindowHandle -eq $handle.ToInt32()){$withinWindow=$true; break}
                    $parent=$walker.GetParent($parent)
                }
                if (-not $withinWindow) { Reply @{ ok = $true; data = @{} }; break }
                $namedAddress = $item.Name.Trim() -in @("地址和搜索栏", "地址栏", "搜索或输入网址",
                    "address and search bar", "address bar", "search or enter address")
                if ($withinDocument -and [SundayUiForeground]::IsDocumentSearchLabel($item.Name + " " + $item.HelpText)) {
                    $surface = "search"
                } elseif (-not $withinDocument -and $namedAddress -and $req.search_only -ne $true) {
                    $surface = "address"
                } else { Reply @{ ok = $true; data = @{} }; break }
                $valuePattern = $null
                if (-not $focus.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valuePattern) -or
                    $valuePattern.Current.IsReadOnly) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $identity = @($focus.GetRuntimeId())
                $value = [string]$valuePattern.Current.Value
                if ($identity.Count -eq 0 -or [SundayUiForeground]::GetForegroundWindow() -ne $handle -or
                    -not $focus.Current.HasKeyboardFocus) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $field = if ([string]::Equals($value, [string]$req.expected, [StringComparison]::Ordinal)) { "match" }
                    elseif ($value.Length -eq 0) { "empty" } else { "other" }
                Reply @{ ok = $true; data = @{ identity = $identity; field = $field; surface = $surface } }
            }
            "set_edit_value" {
                $hwnd = [IntPtr][long]$req.hwnd
                $text = [string]$req.text
                if ($hwnd -eq [IntPtr]::Zero -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd -or
                    $text.Length -eq 0 -or $text.Length -gt 240 -or $text -match '[\x00-\x1f]') {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                $point = New-Object System.Windows.Point ([double]$req.x), ([double]$req.y)
                $root = $AE::FromHandle($hwnd)
                if ($null -eq $root) { Reply @{ ok = $true; data = @{ outcome = "missing" } }; break }
                $focused = $AE::FocusedElement
                if ($null -ne $focused -and $focused.Current.IsPassword) {
                    Reply @{ ok = $true; data = @{ outcome = "secure" } }; break
                }
                $condition = New-Object System.Windows.Automation.PropertyCondition(
                    $AE::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
                $matchesAtPoint = @()
                foreach ($edit in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)) {
                    $item = $edit.Current
                    if ($item.IsEnabled -and -not $item.IsPassword -and -not $item.IsOffscreen -and
                        $item.IsKeyboardFocusable -and -not $item.BoundingRectangle.IsEmpty -and
                        $item.BoundingRectangle.Contains($point)) { $matchesAtPoint += $edit }
                }
                if ($matchesAtPoint.Count -ne 1) {
                    Reply @{ ok = $true; data = @{ outcome = [SundayUiForeground]::SetLegacyEdit($hwnd, [int]$req.x, [int]$req.y, $text) } }
                    break
                }
                $target = $matchesAtPoint[0]
                if ([SundayUiForeground]::GetForegroundWindow() -ne $hwnd) {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                if (-not $target.Current.HasKeyboardFocus) {
                    $target.SetFocus()
                    if (-not $target.Current.HasKeyboardFocus) { Start-Sleep -Milliseconds 70 }
                }
                if (-not $target.Current.HasKeyboardFocus -or $target.Current.IsPassword) {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                $pattern = $null
                if (-not $target.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
                    Reply @{ ok = $true; data = @{ outcome = "keyboard" } }; break
                }
                if ($pattern.Current.IsReadOnly -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd) {
                    Reply @{ ok = $true; data = @{ outcome = "blocked" } }; break
                }
                if ($pattern.Current.Value -cne $text) { $pattern.SetValue($text) }
                if ([SundayUiForeground]::GetForegroundWindow() -eq $hwnd -and $pattern.Current.Value -ceq $text) {
                    # Some providers send keyboard focus to the document during SetValue.
                    # Restore this exact verified nonsensitive field, not the window.
                    if (-not $target.Current.HasKeyboardFocus) { $target.SetFocus() }
                    Reply @{ ok = $true; data = @{ outcome = "verified" } }
                } else {
                    Reply @{ ok = $true; data = @{ outcome = "uncertain" } }
                }
            }
            "browser_ref" {
                $hwnd = [IntPtr][long]$req.hwnd
                $n = Find-Ref ([string]$req.ref)
                if ($null -eq $n -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd -or
                    [int]$req.snapshot -ne $script:snapshotId) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $c = $n.Current
                $role = $c.ControlType.ProgrammaticName -replace "ControlType\.", ""
                $identity = @($n.GetRuntimeId())
                $search = $req.kind -eq "search"
                if ($role -cne [string]$req.role -or
                    ($identity -join ",") -cne (@($req.identity) -join ",") -or
                    -not $c.IsEnabled -or $c.IsPassword -or $c.IsOffscreen -or
                    -not (Test-PageAncestor $n $hwnd)) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                if ($search) {
                    $valuePattern = $null
                    if ($role -ne "Edit" -or -not $c.IsKeyboardFocusable -or
                        -not [SundayUiForeground]::IsDocumentSearchLabel($c.Name) -or
                        -not $n.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$valuePattern) -or
                        $valuePattern.Current.IsReadOnly) {
                        Reply @{ ok = $true; data = @{} }; break
                    }
                } elseif ($role -notin @("Button", "Hyperlink")) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $rect = $c.BoundingRectangle
                if ($rect.IsEmpty -or $rect.Width -lt 4 -or $rect.Height -lt 4) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                $x = [int]($rect.X + $rect.Width / 2)
                $y = [int]($rect.Y + $rect.Height / 2)
                $hit = $AE::FromPoint((New-Object System.Windows.Point ([double]$x), ([double]$y)))
                $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
                $same = $false
                for ($depth = 0; $depth -lt 10 -and $null -ne $hit; $depth++) {
                    if ((@($hit.GetRuntimeId()) -join ",") -ceq ($identity -join ",")) { $same = $true; break }
                    $hit = $walker.GetParent($hit)
                }
                if (-not $same -or [SundayUiForeground]::GetForegroundWindow() -ne $hwnd) {
                    Reply @{ ok = $true; data = @{} }; break
                }
                Reply @{ ok = $true; data = @{ x=$x; y=$y } }
            }
            "tree" {
                $hwnd = [IntPtr][long]$req.hwnd
                $el = $AE::FromHandle($hwnd)
                if ($null -eq $el) { Reply @{ ok = $false; error = "element_not_found" }; break }

                $sw = [System.Diagnostics.Stopwatch]::StartNew()
                $state = Select-WindowState ($hwnd.ToInt64()) $el ([string]$req.generation)
                $eventBefore = if ($null -ne $state.watch) { $state.watch.Sequence } else { 0 }
                Sync-Removed $state
                $cache = Build-Cache
                [void]$cache.Activate()
                try {
                    $all = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
                } finally {
                    [void]$cache.Pop()
                }

                $script:refs = @{}
                $script:secureRefs = @{}
                $script:snapshotHwnd = $hwnd.ToInt64()
                $script:nextSnapshotId++
                $script:snapshotId = $script:nextSnapshotId
                $pending = New-Object System.Collections.ArrayList
                $counts = @{}
                $maxNodes = 400
                if ($null -ne $req.max_nodes) { $maxNodes = [int]$req.max_nodes }
                $limit = [Math]::Min($all.Count, $maxNodes)
                $nodes = New-Object System.Collections.ArrayList
                $seen = 0
                $browserButtons = 0
                $browserEdits = 0
                for ($i = 0; $i -lt $all.Count; $i++) {
                    $n = $all.Item($i)
                    $c = $n.Cached
                    $role = $c.ControlType.ProgrammaticName -replace "ControlType\.", ""
                    # 滚动容器和装饰性容器对模型没有决策价值，只保留有名字或有交互角色的节点。
                    $interactive = $role -in @("Button", "Edit", "Document", "Hyperlink", "CheckBox", "RadioButton",
                        "ComboBox", "ListItem", "MenuItem", "TabItem", "Slider", "Spinner", "TreeItem",
                        "SplitButton", "MenuItem", "Text", "DataItem", "Header", "HeaderItem", "Image")
                    $nm = $c.Name
                    if ($null -eq $nm) { $nm = "" }
                    # 密码框要拦住，不让模型往里打字。拆成两步写，避免整行被当成敏感赋值。
                    $secureFlag = $false
                    if ($c.IsPassword) { $secureFlag = $true; $nm = "" }
                    if (-not $interactive -and $nm.Trim() -eq "") { continue }
                    if ($pending.Count -ge $limit) { $seen = $all.Count - $i; break }
                    $browserIdentity = $null
                    $inspectBrowserRole = ($role -in @("Button", "Hyperlink") -and $browserButtons -lt 32) -or
                        ($role -eq "Edit" -and $browserEdits -lt 8 -and $c.IsKeyboardFocusable -and
                            [SundayUiForeground]::IsDocumentSearchLabel($nm))
                    if ($req.browser -eq $true -and $sw.ElapsedMilliseconds -lt 1200 -and $inspectBrowserRole -and
                        $nm.Length -le 120 -and $nm.Trim() -ne "" -and -not $secureFlag -and
                        -not $c.IsOffscreen -and $c.IsEnabled) {
                        if ($role -eq "Edit") { $browserEdits++ } else { $browserButtons++ }
                        try {
                            if ([SundayUiForeground]::GetForegroundWindow() -eq $hwnd -and
                                (Test-PageAncestor $n $hwnd)) {
                                $browserIdentity = @($n.GetRuntimeId())
                            }
                        } catch { } # AX support is best-effort; never broaden scope on errors.
                    }
                    if ($nm.Length -gt 120) { $nm = $nm.Substring(0, 120) }
                    $rect = $c.BoundingRectangle
                    $bounds = if ([double]::IsInfinity($rect.X) -or [double]::IsNaN($rect.X)) { @(0,0,0,0) }
                              else { @([int]$rect.X,[int]$rect.Y,[int]$rect.Width,[int]$rect.Height) }
                    $runtimeKey = Runtime-Key $n $true
                    if ($runtimeKey) {
                        if (!$counts.ContainsKey($runtimeKey)) { $counts[$runtimeKey] = 0 }
                        $counts[$runtimeKey]++
                    }
                    $row = [ordered]@{
                        ref      = ''
                        role     = $role
                        name     = $nm
                        cls      = $c.ClassName
                        enabled  = [bool]$c.IsEnabled
                        offscreen = [bool]$c.IsOffscreen
                        focusable = [bool]$c.IsKeyboardFocusable
                        focused  = [bool]$c.HasKeyboardFocus
                        secure   = $secureFlag
                        bounds   = $bounds
                        browser_identity = $browserIdentity
                    }
                    [void]$pending.Add(@{ key=$runtimeKey; row=$row; element=$n; secure=$secureFlag })
                }
                $nextIdentities = @{}
                foreach ($item in $pending) {
                    $k = $item.key
                    $ref = $null
                    if ($k -and $counts[$k] -eq 1 -and $state.identities.ContainsKey($k)) {
                        $ref = $state.identities[$k]
                    }
                    if (!$ref) {
                        $script:nextRef++
                        $ref = "e$($script:refStart + $script:nextRef)"
                    }
                    if ($k -and $counts[$k] -eq 1) { $nextIdentities[$k] = $ref }
                    $item.row.ref = $ref
                    $script:refs[$ref] = $item.element
                    $script:secureRefs[$ref] = $item.secure
                    [void]$nodes.Add($item.row)
                }
                $state.refs = $script:refs
                $state.secure = $script:secureRefs
                $state.identities = $nextIdentities
                $state.snapshot = $script:snapshotId
                $state.used = $script:snapshotId
                $state.version++
                $eventAfter = if ($null -ne $state.watch) { $state.watch.Sequence } else { 0 }
                $sw.Stop()
                $truncated = $seen -gt 0
                Reply @{
                    ok = $true
                    data = @{
                        snapshot = $script:snapshotId
                        epoch = $state.epoch
                        version = $state.version
                        event_before = $eventBefore
                        event_after = $eventAfter
                        event_subscribed = ($null -ne $state.watch -and $state.watch.Complete)
                        nodes = $nodes
                        total = $all.Count
                        returned = $nodes.Count
                        truncated = $truncated
                        elapsed_ms = $sw.ElapsedMilliseconds
                    }
                }
            }
            "element" {
                $n = Find-Ref ([string]$req.ref)
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                Reply @{ ok = $true; data = @{
                    bounds = (Get-NodeRect $n); native_handle = [long]$n.Current.NativeWindowHandle
                } }
            }
            "invoke_at_point" {
                # Discovery failures occur before dispatch: the caller may use
                # its ordinary target-window input route. After Invoke begins,
                # a provider/transport error is uncertain, not unsupported.
                try {
                    $cold = $script:lastInvokeQueryHwnd -ne [long]$req.hwnd -and $script:lastScrollQueryHwnd -ne [long]$req.hwnd
                    $script:lastInvokeQueryHwnd = [long]$req.hwnd
                    $empty = $false
                    $pat = Find-OwnInvoke $req ([ref]$empty)
                    # As with scroll discovery, a new provider may populate its tree
                    # asynchronously. Retry only missing matches, never ambiguity
                    # or a disabled control; invocation has not happened yet.
                    if ($cold -and $empty) {
                        foreach ($wait in @(100, 250, 500)) {
                            [System.Threading.Thread]::Sleep($wait)
                            $pat = Find-OwnInvoke $req ([ref]$empty)
                            if (!$empty) { break }
                        }
                    }
                } catch {
                    Reply @{ ok=$true; data=@{ state="unsupported"; reason=$_.Exception.Message } }; break
                }
                if ($null -eq $pat) { Reply @{ ok=$true; data=@{ state="unsupported" } }; break }
                $pat.Invoke()
                Reply @{ ok=$true; data=@{ state="invoked" } }
            }
            "scroll_target" {
                $horizontal = [string]$req.axis -eq 'horizontal'
                try {
                    $cold = !$req.ref -and $script:lastScrollQueryHwnd -ne [long]$req.hwnd
                    $script:lastScrollQueryHwnd = [long]$req.hwnd
                    $pat = Find-OwnScroll $req $horizontal
                    # Providers can build their accessibility tree asynchronously on the first client request.
                    # Retry discovery only; a Scroll request is never replayed.
                    if ($cold -and $null -eq $pat) {
                        foreach ($wait in @(100, 250, 500)) {
                            [System.Threading.Thread]::Sleep($wait)
                            $pat = Find-OwnScroll $req $horizontal
                            if ($null -ne $pat) { break }
                        }
                    }
                } catch {
                    if ($req.ref) { throw }
                    Reply @{ ok=$true; data=@{ state="unsupported"; reason=$_.Exception.Message } }; break
                }
                if ($null -eq $pat) { Reply @{ ok=$true; data=@{ state="unsupported" } }; break }
                $before = Get-ScrollPercent $pat $horizontal
                $increment = ($horizontal -and $req.delta -gt 0) -or (!$horizontal -and $req.delta -lt 0)
                $amount = if ($increment) { [System.Windows.Automation.ScrollAmount]::SmallIncrement } else { [System.Windows.Automation.ScrollAmount]::SmallDecrement }
                $bound = ($increment -and $before -ge 100) -or (!$increment -and $before -eq 0)
                if (!$bound) {
                    for ($i=0; $i -lt [Math]::Abs([int]$req.delta); $i++) {
                        if ($horizontal) { $pat.ScrollHorizontal($amount) } else { $pat.ScrollVertical($amount) }
                    }
                }
                $after = Get-ScrollPercent $pat $horizontal
                if (!$bound -and $after -eq $before) {
                    # Some providers update their reported scroll position on the next render.
                    [System.Threading.Thread]::Sleep(60)
                    $after = Get-ScrollPercent $pat $horizontal
                }
                Reply @{ ok=$true; data=@{ state="handled"; before=$before; after=$after; boundary=$bound } }
            }
            "write_value" {
                $ref = [string]$req.ref
                $n = Find-Ref $ref
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                $pattern = $null
                if (-not $n.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern,
                    [ref]$pattern) -or $pattern.Current.IsReadOnly) {
                    Reply @{ ok = $false; error = "element has no writable ValuePattern" }; break
                }
                # Set the selected element only. No SetFocus, clipboard or simulated input.
                $pattern.SetValue([string]$req.text)
                # Do not read password values, and never send the value in the receipt.
                $verified = $false
                if (-not $script:secureRefs[$ref] -and -not $n.Current.IsPassword) {
                    try { $verified = [string]::Equals($pattern.Current.Value, [string]$req.text,
                                                      [System.StringComparison]::Ordinal) } catch { }
                }
                Reply @{ ok = $true; data = @{ verified = $verified } }
            }
            "invoke" {
                $ref = [string]$req.ref
                $n = Find-Ref $ref
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                $pattern = $null
                $invoked = $false
                $bounds = Get-NodeRect $n
                if ($n.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
                    $pattern.Invoke()
                    $invoked = $true
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) {
                    $pattern.Select()
                    $invoked = $true
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$pattern)) {
                    $pattern.Toggle()
                    $invoked = $true
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$pattern)) {
                    $pattern.Expand()
                    $invoked = $true
                }
                Reply @{ ok = $true; data = @{
                    invoked = $invoked
                    x = [int]($bounds[0] + $bounds[2] / 2)
                    y = [int]($bounds[1] + $bounds[3] / 2)
                    bounds = $bounds
                } }
            }
            "focus" {
                $n = Find-Ref ([string]$req.ref)
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                $n.SetFocus()
                Reply @{ ok = $true; data = @{ focused = $true } }
            }
            "value" {
                $ref = [string]$req.ref
                $n = Find-Ref $ref
                if ($null -eq $n) { Reply @{ ok = $false; error = "stale_ref" }; break }
                # 密码框只报存在，不读内容：树里标了 secure 的 ref 一律拒绝取值。
                if (($script:secureRefs.ContainsKey($ref) -and $script:secureRefs[$ref]) -or $n.Current.IsPassword) {
                    Reply @{ ok = $false; error = "secure_element" }
                    break
                }
                $pattern = $null
                $text = ""
                $kind = "none"
                if ($n.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$pattern)) {
                    $text = $pattern.Current.Value
                    $kind = "value"
                } elseif ($n.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$pattern)) {
                    $text = $pattern.DocumentRange.GetText(2000)
                    $kind = "text"
                } else {
                    $text = $n.Current.Name
                    $kind = "name"
                }
                Reply @{ ok = $true; data = @{ kind = $kind; text = $text } }
            }
            "window" {
                $hwnd = [IntPtr][long]$req.hwnd
                $el = $AE::FromHandle($hwnd)
                if ($null -eq $el) { Reply @{ ok = $false; error = "element_not_found" }; break }
                $c = $el.Current
                Reply @{ ok = $true; data = @{
                    name = $c.Name
                    cls = $c.ClassName
                    bounds = (Get-NodeRect $el)
                } }
            }
            default { Reply @{ ok = $false; error = "unknown_op" } }
        }
    } catch {
        Reply @{ ok = $false; error = $_.Exception.Message }
    }
}

foreach ($key in @($script:windows.Keys)) { Drop-Window $key }
