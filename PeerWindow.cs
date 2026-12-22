using System;
using System.IO;
using System.Diagnostics;
using System.Drawing;
using System.Text;
using System.Windows.Forms;
using System.Threading;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class PeerWindow : Form {
    string dir = AppDomain.CurrentDomain.BaseDirectory;
    WebView2 view = new WebView2();
    Process bridge;
    bool test, closing, busy;
    static Mutex singleton;
    const string Title = "PeerLink   ·   三人群聊";
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern IntPtr FindWindow(string c,string t);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr p);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr p,int n);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr p);

    [STAThread] public static void Main(string[] args) {
        bool preview = args.Length == 1 && args[0]=="--preview";
        if (!preview) {
            bool first;
            singleton=new Mutex(true,@"Local\PeerLink_Window_1_5",out first);
            if(!first) {
                var other=FindWindow(null,Title);
                if(other!=IntPtr.Zero){if(IsIconic(other))ShowWindow(other,9);SetForegroundWindow(other);}
                return;
            }
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new PeerWindow(preview));
        GC.KeepAlive(singleton);
    }

    public PeerWindow(bool preview) {
        test=preview;
        Text=Title;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen;
        BackColor=Color.White;
        var screen=Screen.PrimaryScreen.WorkingArea;
        double scale;
        using(Graphics z=Graphics.FromHwnd(IntPtr.Zero)) scale=z.DpiX/96.0;
        Size=new Size(Math.Min((int)(1180*scale),screen.Width-24),Math.Min((int)(836*scale),screen.Height-24));
        MinimumSize=new Size(750,540);
        view.Dock=DockStyle.Fill;
        Controls.Add(view);
        Shown+=Boot;
        FormClosing+=OnClose;
    }
    void OnClose(object sender,FormClosingEventArgs e) {
        if (!test && busy && e.CloseReason==CloseReason.UserClosing &&
            MessageBox.Show("关闭后将停止后续发言，已发出的请求仍会在后台完成。要关闭吗？","PeerLink",
                MessageBoxButtons.YesNo,MessageBoxIcon.Question)!=DialogResult.Yes) {e.Cancel=true;return;}
        closing=true;
        try {if(bridge!=null)bridge.StandardInput.Close();}catch{}
    }
    void Fail(string reason) {
        if(closing)return;
        if(test) File.WriteAllText(Path.Combine(dir,"preview-error.txt"),reason);
        else MessageBox.Show(reason,"PeerLink",MessageBoxButtons.OK,MessageBoxIcon.Warning);
        busy=false;
        Close();
    }
    string FindPython() {
        var configured=Environment.GetEnvironmentVariable("PEERLINK_PYTHON");
        if(!String.IsNullOrWhiteSpace(configured)) {
            if(Path.IsPathRooted(configured) && File.Exists(configured))return configured;
            throw new FileNotFoundException("请将 PEERLINK_PYTHON 设为 Python 可执行文件的完整路径。");
        }
        string local=Path.Combine(dir,".venv","Scripts","python.exe");
        if(File.Exists(local))return local;
        foreach(string folder in (Environment.GetEnvironmentVariable("PATH")??"").Split(';')) {
            var candidate=folder.Trim().Trim('"');
            if(!Path.IsPathRooted(candidate) || candidate.IndexOf("WindowsApps",StringComparison.OrdinalIgnoreCase)>=0)continue;
            string p=Path.Combine(candidate,"python.exe");
            if(File.Exists(p))return p;
        }
        throw new FileNotFoundException("请安装 Python 3.11+，或按 README 创建 .venv。");
    }
    async void Boot(object sender,EventArgs args) {
        try {
            var appDir=new DirectoryInfo(dir);
            var folder=Path.Combine(appDir.FullName,test?"PreviewView":"View");
            var opts=new CoreWebView2EnvironmentOptions("--disable-features=msEdgeSidebarV2 --disable-background-networking");
            var env=await CoreWebView2Environment.CreateAsync(null,folder,opts);
            await view.EnsureCoreWebView2Async(env);
            var core=view.CoreWebView2;
            core.Settings.AreDevToolsEnabled=false;
            core.Settings.AreHostObjectsAllowed=false;
            core.Settings.AreDefaultContextMenusEnabled=false;
            core.Settings.IsStatusBarEnabled=false;
            core.Settings.IsPasswordAutosaveEnabled=false;
            core.Settings.IsGeneralAutofillEnabled=false;
            core.NewWindowRequested+=(a,b)=>{b.Handled=true;};
            core.PermissionRequested+=(a,b)=>{b.State=CoreWebView2PermissionState.Deny;};
            core.NavigationStarting+=(a,b)=>{if (b.Uri!="about:blank" && !b.Uri.StartsWith("data:text/html"))b.Cancel=true;};
            core.DownloadStarting+=(a,b)=>{b.Cancel=true;};
            core.WebMessageReceived+=Incoming;
            string python=FindPython();
            var s=new ProcessStartInfo(python,"-I -B \""+Path.Combine(dir,"peerlink_ui.py")+"\"") {
                UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=dir,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
                StandardOutputEncoding=new UTF8Encoding(false),StandardErrorEncoding=new UTF8Encoding(false)
            };
            s.EnvironmentVariables.Remove("PEERLINK_PREVIEW");
            if(test){
                s.EnvironmentVariables["LOCALAPPDATA"]=Path.Combine(dir,"fixture");
                s.EnvironmentVariables["PEERLINK_PREVIEW"]="1";
            }
            s.EnvironmentVariables.Remove("OPENAI_API_KEY");s.EnvironmentVariables.Remove("GEMINI_API_KEY");
            s.EnvironmentVariables.Remove("CODEX_API_KEY");s.EnvironmentVariables.Remove("PEERLINK_CHILD");
            bridge=new Process(){StartInfo=s,EnableRaisingEvents=true};
            bridge.OutputDataReceived+=(o,v)=>{
                if(v.Data!=null && !closing && IsHandleCreated) {
                    BeginInvoke((Action)(()=>{if(!closing)core.PostWebMessageAsJson(v.Data);}));
                }
            };
            bridge.ErrorDataReceived+=(o,v)=>{};
            bridge.Exited+=(o,v)=>{if(!closing && IsHandleCreated) BeginInvoke((Action)(()=>Fail("本地通信进程意外退出。请检查程序文件后重新打开。")));};
            bridge.Start();
            bridge.BeginOutputReadLine();
            bridge.BeginErrorReadLine();
            core.NavigateToString(File.ReadAllText(Path.Combine(dir,"view.html"),Encoding.UTF8));
            if(test) {
                for(int i=0;i<45;i++){
                    await System.Threading.Tasks.Task.Delay(220);
                    if(await core.ExecuteScriptAsync("document.body.dataset.ready==='yes'")=="true")break;
                }
                await System.Threading.Tasks.Task.Delay(550);
                using(var output=File.Create(Path.Combine(dir,"preview.png")))
                    await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,output);
                string verify=await core.ExecuteScriptAsync("window.smokeTest ? window.smokeTest() : 'failed'");
                File.WriteAllText(Path.Combine(dir,"preview-results.txt"),verify);
                await System.Threading.Tasks.Task.Delay(250);
                using(var output=File.Create(Path.Combine(dir,"compose.png")))
                    await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,output);
                Close();
            }
        }catch(Exception ex){Fail(ex.Message);}
    }
    void Transmit(string line) {
        byte[] bytes=Encoding.UTF8.GetBytes(line+"\n");
        bridge.StandardInput.BaseStream.Write(bytes,0,bytes.Length);
        bridge.StandardInput.BaseStream.Flush();
    }
    void Pick(string type,string scope) {
        if(closing || test)return;
        try {
            string[] paths;
            if(type=="files"){
                using(var f=new OpenFileDialog()){
                    f.Title="选择共享资料（支持多选）";
                    f.Filter="文档、表格和演示文稿|*.pdf;*.docx;*.xlsx;*.pptx;*.txt;*.csv;*.tsv;*.md;*.tex|所有文件（包括代码）|*.*";
                    f.FilterIndex=2; f.Multiselect=true; f.CheckFileExists=true;
                    f.RestoreDirectory=true; f.DereferenceLinks=false;
                    if(f.ShowDialog(this)!=DialogResult.OK)return;
                    paths=f.FileNames;
                }
            }else{
                using(var f=new FolderBrowserDialog()){
                    f.Description="选择项目文件夹，稍后可勾选文件并预览将发送的文字";
                    f.ShowNewFolderButton=false;
                    if(f.ShowDialog(this)!=DialogResult.OK)return;
                    paths=new string[]{f.SelectedPath};
                }
            }
            if(paths.Length>80){MessageBox.Show(this,"一次最多选择 80 个文件，也可以选择文件夹。","PeerLink");return;}
            string[] encoded=Array.ConvertAll(paths,p=>Convert.ToBase64String(Encoding.UTF8.GetBytes(p)));
            Transmit("!pick|"+scope+"|"+String.Join(",",encoded));
        }catch{if(!closing)MessageBox.Show(this,"未能读取所选路径。","PeerLink");}
    }
    void Incoming(object sender,CoreWebView2WebMessageReceivedEventArgs e) {
        if(closing || e.Source!="about:blank")return;
        try {
            string text=e.TryGetWebMessageAsString();
            if(text.StartsWith("!"))return; // Reserved for native picker input only.
            if(text.StartsWith("pick|")){
                var args=text.Split('|');
                if(args.Length==3 && (args[1]=="files" || args[1]=="folder") &&
                    System.Text.RegularExpressions.Regex.IsMatch(args[2],@"\A[a-f0-9]{24}\z")){
                    BeginInvoke((Action)(()=>Pick(args[1],args[2])));
                }
                return;
            }
            if(text.StartsWith("copy:")){Clipboard.SetText(text.Substring(5));return;}
            if(text=="busy" || text=="idle"){busy=text=="busy";return;}
            if(text.Length>130000 || text.IndexOfAny(new char[]{'\r','\n'})>=0)return;
            Transmit(text);
        } catch(Exception ex){if(!closing)MessageBox.Show(ex.Message,"PeerLink");}
    }
}
