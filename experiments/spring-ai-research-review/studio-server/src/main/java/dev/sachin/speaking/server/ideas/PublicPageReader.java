package dev.sachin.speaking.server.ideas;

import java.net.*;
import org.jsoup.Jsoup;
import dev.sachin.speaking.domain.StudioTypes.SourceDocument;

/** Fetches bounded public HTML/text excerpts; never executes page scripts. */
public final class PublicPageReader {
    public SourceDocument read(String address) throws Exception {
        URI uri=URI.create(address);
        for(int redirect=0;redirect<4;redirect++) {
            validate(uri);
            var response=Jsoup.connect(uri.toString()).userAgent("SpeakingStudio/0.1 (source research)")
                .timeout(12000).maxBodySize(750000).followRedirects(false).ignoreHttpErrors(true).execute();
            if(response.statusCode()/100==3) {uri=uri.resolve(response.header("Location"));continue;}
            if(response.statusCode()!=200) throw new IllegalStateException("Source page returned "+response.statusCode());
            String type=response.contentType();
            if(type==null || !(type.startsWith("text/") || type.contains("xhtml"))) throw new IllegalArgumentException("Only public HTML and text pages are supported");
            return extract(uri,type,response.body());
        }
        throw new IllegalStateException("Too many source redirects");
    }
    static SourceDocument extract(URI uri,String type,String html) {
            var document=Jsoup.parse(html,uri.toString());document.select("script,style,nav,header,footer,noscript,svg,form").remove();
            var body=document.selectFirst("main,article");if(body==null)body=document.body();
            String text=(type.startsWith("text/plain") || type.contains("markdown") ? html : body.wholeText()).replaceAll("[ \\t]+"," ").replaceAll("\\n\\s*\\n+","\n\n").strip();
            if(text.length()<150) throw new IllegalStateException("Source page has too little readable text");
            if(text.length()>12000)text=text.substring(0,12000);
            String title=(document.title().isBlank() ? uri.getHost()+uri.getPath() : document.title()).strip();
            // A web page's title is display metadata; conform to the app's bounded title contract.
            if(title.length()>300) {
                int end=299;if(Character.isHighSurrogate(title.charAt(end-1)))end--;
                title=title.substring(0,end)+"…";
            }
            return new SourceDocument("web-"+Integer.toUnsignedString(uri.toString().hashCode(),16),title,uri.toString(),text);
    }
    public static void validate(URI uri) throws Exception {
        if(!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost()==null || uri.getUserInfo()!=null || (uri.getPort()!=-1 && uri.getPort()!=443)) throw new IllegalArgumentException("Source must be a public HTTPS URL");
        for(var address:InetAddress.getAllByName(uri.getHost())) {
            var bytes=address.getAddress();int first=Byte.toUnsignedInt(bytes[0]);
            if(address.isAnyLocalAddress() || address.isLoopbackAddress() || address.isSiteLocalAddress() || address.isLinkLocalAddress() || address.isMulticastAddress()
                || (bytes.length==16 && (first&254)==252) || (bytes.length==4 && (first==0 || first>=224 || (first==100 && (Byte.toUnsignedInt(bytes[1])&192)==64) || (first==198 && (Byte.toUnsignedInt(bytes[1])==18 || Byte.toUnsignedInt(bytes[1])==19))))) throw new IllegalArgumentException("Private source addresses are not allowed");
        }
    }
}
