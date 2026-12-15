// The OS Evergreen runtime owns networking and decoding. No browser IPC,
// cookies, command-line switches or WebView objects are shared with CEF.
using System;
using System.IO;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
internal sealed class Media : Form {
    readonly WebView2 view = new WebView2 {Dock=DockStyle.Fill};
    readonly TextBox location = new TextBox {Dock=DockStyle.Top, ReadOnly=true, TabStop=false};
    static bool Allowed(string value) {
        Uri u;
        return value.Length <= 8192 && Uri.TryCreate(value, UriKind.Absolute, out u)
            && u.UserInfo.Length == 0 && u.Host.Length != 0 && u.Host != "hwigoat.localhost"
            && (u.Scheme == Uri.UriSchemeHttps || (u.Scheme == Uri.UriSchemeHttp && u.Host=="127.0.0.1"));
    }
    [STAThread] static int Main(string[] args) {
        if(args.Length!=1 || !Allowed(args[0])) return 2;
        Application.EnableVisualStyles();
        Application.Run(new Media(args[0]));
        return Environment.ExitCode;
    }
    Media(string page) {
        Text="Hwigoat The Next | WebView2";
        Width=1100; Height=700;
        Controls.Add(view); Controls.Add(location);
        Shown += async delegate {
            try {
                var folder=Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"),"HwigoatRust-Next-Media");
                var env=await CoreWebView2Environment.CreateAsync(null,folder);
                await view.EnsureCoreWebView2Async(env);
                var web=view.CoreWebView2;
                Text+=" "+env.BrowserVersionString;
                web.Settings.AreHostObjectsAllowed=false;
                web.Settings.IsWebMessageEnabled=false;
                web.Settings.IsPasswordAutosaveEnabled=false;
                web.Settings.IsGeneralAutofillEnabled=false;
                web.Settings.AreDevToolsEnabled=false;
                web.Settings.AreDefaultContextMenusEnabled=false;
                view.AllowExternalDrop=false;
                web.NewWindowRequested += (s,e)=>e.Handled=true;
                web.PermissionRequested += (s,e)=>e.State=CoreWebView2PermissionState.Deny;
                web.DownloadStarting += (s,e)=>e.Cancel=true;
                web.LaunchingExternalUriScheme += (s,e)=>e.Cancel=true;
                web.NavigationStarting += (s,e)=>e.Cancel=!Allowed(e.Uri);
                web.SourceChanged += (s,e)=>{location.Text=web.Source;location.SelectionStart=0;};
                web.Navigate(page);
            } catch(Exception) {
                Environment.ExitCode=3;
                MessageBox.Show(this,"Microsoft Edge WebView2 Evergreen 런타임을 확인하세요.","휘고트 호환 재생");
                Close();
            }
        };
    }
}
